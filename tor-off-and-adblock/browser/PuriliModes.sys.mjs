/* Purili: Tor and no-Tor window modes, and ad blocking.
 *
 * Runs in the browser's own privileged code. PuriliModes.startup() must run
 * before the first window opens and PuriliModes.initWindow() in every browser
 * window (see purili.manifest).
 *
 * PURILI_MODE=without-tor   the orange browser copy; anything else means Tor
 * PURILI_HANDOFF_SOCKET     Tor copy: where to ask the broker
 *                           orange copy: where addresses arrive
 *
 * No file of ours is placed under chrome://browser/content/ or any other
 * address a website can read, so nothing here lets a site recognise Purili.
 */
const { AddonManager } = ChromeUtils.importESModule(
  "resource://gre/modules/AddonManager.sys.mjs"
);
const { setTimeout } = ChromeUtils.importESModule(
  "resource://gre/modules/Timer.sys.mjs"
);

const TOR = Services.env.get("PURILI_MODE") !== "without-tor";
const SOCKET = Services.env.get("PURILI_HANDOFF_SOCKET");
const UBLOCK = "uBlock0@raymondhill.net";
const ADBLOCK_PREF = "purili.adblock.tor";
const OPEN_TOPIC = "purili-open-without-tor";

// -- Preferences ---------------------------------------------------------

const defaults = Services.prefs.getDefaultBranch("");

function set(name, value) {
  if (typeof value === "boolean") {
    defaults.setBoolPref(name, value);
  } else if (typeof value === "number") {
    defaults.setIntPref(name, value);
  } else {
    defaults.setStringPref(name, value);
  }
}

function setDefaults() {
  // Extensions change only with a Purili release, so everyone has the same.
  set("extensions.update.enabled", false);
  set("extensions.update.autoUpdateDefault", false);

  if (TOR) {
    set(ADBLOCK_PREF, false);
  } else {
    // Tor Browser switches off its proxy when TOR_TRANSPROXY is set. It also
    // blocks all name lookups, which this copy needs.
    set("network.dns.disabled", false);
    set("extensions.torbutton.use_nontor_proxy", true);
    // Otherwise a list of .onion short names is fetched from securedrop.org.
    set("browser.urlbar.onionRewrites.enabled", false);
    // .onion addresses never go to the normal name servers.
    set("network.dns.blockDotOnion", true);
    set("privacy.prioritizeonions.enabled", false);
    set("privacy.prioritizeonions.showNotification", false);
    set("browser.startup.homepage", "about:blank");
    set("browser.newtabpage.enabled", false);
    set("app.update.auto", false);
    set("app.update.enabled", false);
    set("browser.download.showTorWarning", false);
    const downloads = Services.env.get("PURILI_DOWNLOADS");
    if (downloads) {
      set("browser.download.dir", downloads);
      set("browser.download.folderList", 2);
    }
  }
}

// -- Talking to the broker -----------------------------------------------

function connect() {
  const file = Cc["@mozilla.org/file/local;1"].createInstance(Ci.nsIFile);
  file.initWithPath(SOCKET);
  return Cc["@mozilla.org/network/socket-transport-service;1"]
    .getService(Ci.nsISocketTransportService)
    .createUnixDomainTransport(file);
}

// Calls onLine for each line received and onClose once at the end.
function readLines(transport, onLine, onClose) {
  const input = transport
    .openInputStream(0, 0, 0)
    .QueryInterface(Ci.nsIAsyncInputStream);
  const reader = Cc["@mozilla.org/scriptableinputstream;1"].createInstance(
    Ci.nsIScriptableInputStream
  );
  reader.init(input);
  let text = "";
  const listener = {
    onInputStreamReady() {
      try {
        text += reader.read(reader.available());
      } catch {
        onClose();
        return;
      }
      const lines = text.split("\n");
      text = lines.pop();
      lines.forEach(line => onLine(JSON.parse(line)));
      input.asyncWait(listener, 0, 0, Services.tm.mainThread);
    },
  };
  input.asyncWait(listener, 0, 0, Services.tm.mainThread);
}

function askBroker(message) {
  return new Promise((resolve, reject) => {
    const transport = connect();
    const line = JSON.stringify(message) + "\n";
    transport
      .openOutputStream(Ci.nsITransport.OPEN_BLOCKING, 0, 0)
      .write(line, line.length);
    readLines(
      transport,
      reply => {
        transport.close(0);
        resolve(reply);
      },
      () => reject(new Error("The Purili launcher did not answer."))
    );
  });
}

// -- Ad blocking ---------------------------------------------------------

const adblock = {
  on: false,
  failed: false,
  _work: Promise.resolve(),

  // Changes run one after the other, so quick clicks can't overlap.
  set(on) {
    this._work = this._work.then(async () => {
      try {
        await (on ? this._install() : this._remove());
        this.on = on;
        this.failed = false;
      } catch (error) {
        console.error("Purili ad blocking:", error);
        this.failed = true;
        this.on = false;
      }
      updateWindows();
    });
    return this._work;
  },

  async _install() {
    this.writeSettings();
    const { ExtensionPermissions } = ChromeUtils.importESModule(
      "resource://gre/modules/ExtensionPermissions.sys.mjs"
    );
    await ExtensionPermissions.add(UBLOCK, {
      permissions: ["internal:privateBrowsingAllowed"],
      origins: [],
    });
    const addon = await AddonManager.getAddonByID(UBLOCK);
    if (!addon) {
      const file = Services.dirsvc.get("GreD", Ci.nsIFile);
      file.append("purili");
      file.append("ublock-origin.xpi");
      await installFile(file);
      await this._running();
      await this._restart();
    }
    await this._running();
  },

  // In Tor windows "off" removes the extension, so the browser is then
  // exactly what it was before the switch was used.
  async _remove() {
    const addon = await AddonManager.getAddonByID(UBLOCK);
    await addon?.uninstall();
  },

  // Resolves when uBlock Origin has started and holds back requests until
  // its lists are ready.
  async _running() {
    await this._until(
      () =>
        WebExtensionPolicy.getByID(UBLOCK)?.extension.backgroundState ===
        "running"
    );
  },

  // On its very first start, uBlock Origin lets requests through while it
  // loads its lists. A second start, once it has noted its version, doesn't.
  async _restart() {
    const { ExtensionStorageIDB } = ChromeUtils.importESModule(
      "resource://gre/modules/ExtensionStorageIDB.sys.mjs"
    );
    const { extension } = WebExtensionPolicy.getByID(UBLOCK);
    const storage = await ExtensionStorageIDB.open(
      ExtensionStorageIDB.getStoragePrincipal(extension)
    );
    await this._until(async () => (await storage.get("version")).version);
    const addon = await AddonManager.getAddonByID(UBLOCK);
    await addon.disable();
    await addon.enable();
    await this._running();
  },

  async _until(condition) {
    for (let i = 0; i < 600; i++) {
      if (await condition()) {
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    throw new Error("uBlock Origin did not start.");
  },

  // uBlock Origin reads these as an administrator's settings, which it
  // applies over its own at every start. Written at once, not in the
  // background, because at startup uBlock Origin must not get there first.
  writeSettings() {
    const data = {
      userSettings: [
        // Lists come with each Purili release, the same for everyone.
        ["autoUpdate", "false"],
        // Looking behind CNAMEs needs a name lookup made by the extension.
        // In Tor windows that must never happen.
        ["cnameUncloakEnabled", String(!TOR)],
      ],
      // Fixed, because uBlock Origin otherwise adds lists by language.
      toOverwrite: {
        filterLists: [
          "ublock-filters",
          "ublock-badware",
          "ublock-privacy",
          "ublock-quick-fixes",
          "ublock-unbreak",
          "easylist",
          "easyprivacy",
          "urlhaus-1",
          "plowe-0",
        ],
      },
    };
    if (TOR) {
      data.toOverwrite.filters = [];
      data.toOverwrite.trustedSiteDirectives = [];
      data.userSettings.push(["contextMenuEnabled", "false"]);
      data.disableDashboard = true;
    }
    const file = Services.dirsvc.get("XREUserNativeManifests", Ci.nsIFile);
    file.append("managed-storage");
    if (!file.exists()) {
      file.create(Ci.nsIFile.DIRECTORY_TYPE, 0o700);
    }
    file.append(UBLOCK + ".json");
    const text = JSON.stringify({
      name: UBLOCK,
      description: "Purili settings for uBlock Origin",
      type: "storage",
      data,
    });
    const stream = Cc[
      "@mozilla.org/network/file-output-stream;1"
    ].createInstance(Ci.nsIFileOutputStream);
    stream.init(file, -1, 0o600, 0);
    stream.write(text, text.length);
    stream.close();
  },
};

async function installFile(file) {
  const install = await AddonManager.getInstallForFile(file);
  if (install.addon?.id !== UBLOCK || install.error) {
    throw new Error(`uBlock Origin can't be installed (${install.error}).`);
  }
  await install.install();
}

// The lists come with each Purili release, so uBlock Origin has no reason to go
// online. Whatever its settings or a future version say, it can't.
function keepOffline(channel) {
  const { loadInfo } = channel.QueryInterface(Ci.nsIChannel);
  if (loadInfo?.loadingPrincipal?.addonPolicy?.id === UBLOCK) {
    channel.cancel(Cr.NS_ERROR_ABORT);
  }
}

// -- Windows -------------------------------------------------------------

// The Purili look replaces these colours. They keep the prototype honest
// about its mode even in the plain Tor Browser window.
const STYLE = `
  :root[purili-mode="without-tor"] #navigator-toolbox {
    background: #ff9a5c !important;
    color: #14150f !important;
  }
  :root[purili-mode="without-tor"] body {
    border: 6px solid #ff9a5c !important;
    border-top: 0 !important;
    box-sizing: border-box;
  }
  .purili-pill { border-radius: 99px; padding: 6px 14px !important; font-weight: 600; }
  .purili-pill > .toolbarbutton-icon { display: none; }
  .purili-pill > .toolbarbutton-text { display: flex !important; }
  #purili-real-ip { background: #14150f; color: #ffffff; margin: auto 6px; }
  #purili-adblock-panel vbox { padding: 16px; max-width: 340px; }
  #purili-adblock-panel h2 { margin: 0 0 8px; font-size: 1.2em; }
  #purili-adblock-panel p { margin: 4px 0 12px; }
  #purili-adblock-panel label { font-weight: 600; display: block; }
`;

// uBlock Origin's own button can switch single sites off and remembers them,
// which would leave a visited site's name on disk. In Tor windows the Purili
// switch is the only control.
const HIDE_UBLOCK_BUTTON = `[data-extensionid="${UBLOCK}"] { display: none !important; }`;

function addStyle(window, css) {
  window.windowUtils.loadSheetUsingURIString(
    "data:text/css," + encodeURIComponent(css),
    window.windowUtils.AUTHOR_SHEET
  );
}

function html(document, tag, text = "") {
  const element = document.createElementNS(
    "http://www.w3.org/1999/xhtml",
    tag
  );
  element.textContent = text;
  return element;
}

function button(document, id, text, onClick) {
  const element = document.createXULElement("toolbarbutton");
  element.id = id;
  element.className = "purili-pill toolbarbutton-1";
  element.setAttribute("label", text);
  element.addEventListener("command", onClick);
  return element;
}

// The site as "host" or "host:port", or null where that makes no sense.
function siteOf(window) {
  const uri = window.gBrowser.currentURI;
  if (!uri.schemeIs("https") && !uri.schemeIs("http")) {
    return null;
  }
  const host = uri.asciiHost.includes(":")
    ? `[${uri.asciiHost}]`
    : uri.asciiHost;
  return uri.port === -1 ? host : `${host}:${uri.port}`;
}

async function openWithoutTor(window, site) {
  let error;
  try {
    ({ error } = await askBroker({ open: site }));
  } catch (failure) {
    ({ message: error } = failure);
  }
  if (error && error !== "Kept on Tor.") {
    window.gBrowser.getNotificationBox().appendNotification("purili", {
      label: error,
      priority: window.gBrowser.getNotificationBox().PRIORITY_WARNING_MEDIUM,
    });
  }
}

function setUpWindow(window) {
  const { document } = window;
  const root = document.documentElement;
  root.setAttribute("purili-mode", TOR ? "tor" : "without-tor");
  const look = document.getElementById("purili-actions");
  if (!look) {
    addStyle(window, STYLE);
  }
  if (TOR) {
    addStyle(window, HIDE_UBLOCK_BUTTON);
  }
  const place = look ?? document.getElementById("nav-bar-customization-target");
  const before = look?.querySelector("#purili-fresh-button") ?? null;
  if (TOR && !look) {
    place.insertBefore(
      button(document, "purili-tor-off", "Open without Tor", () =>
        openWithoutTor(window, siteOf(window))
      ),
      before
    );
  }
  if (!TOR) {
    const notice = html(document, "span", "Sites see your real IP");
    notice.id = "purili-real-ip";
    notice.className = "purili-pill";
    place.insertBefore(notice, before);
  }
  place.insertBefore(
    button(document, "purili-adblock", "", event =>
      showPanel(event.currentTarget)
    ),
    before
  );
  const panel = document.createXULElement("panel");
  document.getElementById("mainPopupSet").append(panel);
  panel.id = "purili-adblock-panel";
  panel.setAttribute("type", "arrow");
  updateWindow(window);
}

function toggle(document, id, title, text, checked, onChange) {
  const row = html(document, "div");
  const label = html(document, "label");
  const input = html(document, "input");
  input.type = "checkbox";
  input.id = id;
  input.checked = checked;
  input.addEventListener("change", () => onChange(input.checked));
  label.append(input, " " + title);
  row.append(label, html(document, "p", text));
  return row;
}

async function showPanel(anchor) {
  const document = anchor.ownerDocument;
  const panel = document.getElementById("purili-adblock-panel");
  const box = document.createXULElement("vbox");
  box.append(html(document, "h2", "Ad and tracker blocking"));
  if (TOR) {
    const { adblock_without_tor } = await askBroker({ get: "settings" }).catch(
      () => ({})
    );
    if (typeof adblock_without_tor === "boolean") {
      box.append(
        toggle(
          document,
          "purili-adblock-without-tor",
          "In windows without Tor",
          "Blocks ads, trackers and known harmful sites.",
          adblock_without_tor,
          on => askBroker({ adblock_without_tor: on })
        )
      );
    }
    box.append(
      toggle(
        document,
        "purili-adblock-tor",
        "In Tor tabs",
        "Pages load faster, but websites can tell you apart from people using Tor Browser.",
        adblock.on,
        on => {
          Services.prefs.setBoolPref(ADBLOCK_PREF, on);
          adblock.set(on);
        }
      )
    );
  } else {
    box.append(
      toggle(
        document,
        "purili-adblock-here",
        "In this window",
        "Lasts until you close the window. Change it for good from a Tor window.",
        adblock.on,
        on => adblock.set(on)
      )
    );
  }
  box.append(
    html(
      document,
      "p",
      "Everyone gets the same block lists, so your settings don’t single you out. Powered by uBlock Origin, which is free and open source."
    )
  );
  panel.replaceChildren(box);
  panel.openPopup(anchor, "bottomright topright");
}

function updateWindow(window) {
  let text = adblock.on ? "Ad block on" : "Ad block off";
  if (adblock.failed) {
    text = "Ad block failed";
  }
  window.document
    .getElementById("purili-adblock")
    ?.setAttribute("label", text);
}

function updateWindows() {
  for (const window of Services.wm.getEnumerator("navigator:browser")) {
    updateWindow(window);
  }
}

// -- Start ---------------------------------------------------------------

function openSite(site) {
  const window = Services.wm.getMostRecentWindow("navigator:browser");
  if (!window) {
    return;
  }
  const { gBrowser } = window;
  if (site) {
    const url = `https://${site}/`;
    const options = {
      triggeringPrincipal: Services.scriptSecurityManager.createNullPrincipal({}),
      loadFlags: Ci.nsIWebNavigation.LOAD_FLAGS_REPLACE_HISTORY,
    };
    if (gBrowser.selectedTab.isEmpty) {
      gBrowser.selectedBrowser.fixupAndLoadURIString(url, options);
    } else {
      gBrowser.selectedTab = gBrowser.addTab(url, options);
    }
  }
  window.focus();
}

let started = false;

export const PuriliModes = {
  startup() {
    if (started) {
      return;
    }
    started = true;
    setDefaults();
    Services.obs.addObserver(keepOffline, "http-on-opening-request");
    Services.obs.addObserver(function ready() {
      Services.obs.removeObserver(ready, "browser-delayed-startup-finished");
      firstWindowReady();
    }, "browser-delayed-startup-finished");
    if (TOR) {
      if (Services.prefs.getBoolPref(ADBLOCK_PREF)) {
        adblock.writeSettings();
      }
      Services.obs.addObserver(subject => {
        const { window, host } = subject.wrappedJSObject;
        openWithoutTor(window, host);
      }, OPEN_TOPIC);
    }
  },

  initWindow(window) {
    setUpWindow(window);
  },
};

function firstWindowReady() {
  if (TOR) {
    if (Services.prefs.getBoolPref(ADBLOCK_PREF)) {
      adblock.set(true);
    }
    return;
  }
  if (!SOCKET) {
    return;
  }
  // Sites wait for the ad blocker, so the first page is filtered too.
  let ready = Promise.resolve();
  readLines(
    connect(),
    message => {
      if ("adblock" in message) {
        ready = adblock.set(message.adblock);
      } else {
        ready.then(() => openSite(message.open));
      }
    },
    () => {}
  );
}
