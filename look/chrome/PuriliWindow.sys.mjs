/* Adds the Purili toolbar, panel and dialogs to each browser window. */

import { TorConnect, TorConnectStage, TorConnectTopics } from "moz-src:///toolkit/modules/TorConnect.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  BrowserWindowTracker: "resource:///modules/BrowserWindowTracker.sys.mjs",
  RFPHelper: "resource://gre/modules/RFPHelper.sys.mjs",
  SearchService: "moz-src:///toolkit/components/search/SearchService.sys.mjs",
  SecurityLevelPrefs: "moz-src:///toolkit/components/securitylevel/SecurityLevel.sys.mjs",
  TorConnectParent: "moz-src:///browser/components/torconnect/TorConnectParent.sys.mjs",
  TorDomainIsolator: "moz-src:///toolkit/components/tor-launcher/TorDomainIsolator.sys.mjs",
});

// The launcher that keeps all traffic inside Tor sets this. "tor" means that
// Tor runs outside the browser and was connected before the window opened, and
// the launcher closes the browser if Tor stops. "without-tor" is the separate
// orange browser.
const LAUNCHER_MODE = Services.env.get("PURILI_MODE");

const HTML = "http://www.w3.org/1999/xhtml";
const SVG = "http://www.w3.org/2000/svg";
const WITHOUT_TOR_TOPIC = "purili-open-without-tor";
const LEVEL_ASKED_PREF = "purili.security_level.asked";
const CONFIRM_FRESH_PREF = "browser.new_identity.confirm_newnym";

const ICONS = {
  route: "M7 17.5a2.25 2.25 0 1 1-4.5 0a2.25 2.25 0 0 1 4.5 0M14.25 6.5a2.25 2.25 0 1 1-4.5 0a2.25 2.25 0 0 1 4.5 0M21.5 17.5a2.25 2.25 0 1 1-4.5 0a2.25 2.25 0 0 1 4.5 0M6 15.6 10.8 8.4M13.2 8.4 18 15.6",
  fresh: "M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.9 2.9M15.5 15.5l2.9 2.9M5.6 18.4l2.9-2.9M15.5 8.5l2.9-2.9",
  close: "M6 6l12 12M18 6 6 18",
  download: "M12 4v11M7 10.5l5 5 5-5M5 20h14",
  eye: "M2.5 12S6 6 12 6s9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6zM12 14.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
};

/** Per-window state, so that nothing is added to the window's globals. */
const windows = new WeakMap();

class PuriliWindowUI {
  constructor(win) {
    this.win = win;
    this.doc = win.document;
  }

  el(tag, props = {}, ...children) {
    const { l10n, args, ...attrs } = props;
    const element = this.doc.createElementNS(HTML, tag);
    for (const [name, value] of Object.entries(attrs)) {
      element.setAttribute(name, value);
    }
    if (l10n) {
      this.doc.l10n.setAttributes(element, l10n, args);
    }
    element.append(...children);
    return element;
  }

  icon(name) {
    const svg = this.doc.createElementNS(SVG, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("class", "purili-icon");
    svg.setAttribute("aria-hidden", "true");
    const path = this.doc.createElementNS(SVG, "path");
    path.setAttribute("d", ICONS[name]);
    svg.append(path);
    return svg;
  }

  /* Toolbar */

  buildToolbar() {
    const { doc } = this;
    doc.l10n.addResourceIds(["browser/purili.ftl"]);
    this.win.windowUtils.loadSheetUsingURIString(
      "chrome://purili/content/browser.css",
      this.win.windowUtils.AUTHOR_SHEET
    );

    const actions = doc.createXULElement("hbox");
    actions.id = "purili-actions";
    actions.setAttribute("skipintoolbarset", "true");
    const button = (id, iconClass) => {
      const b = doc.createXULElement("toolbarbutton");
      b.id = id;
      b.className = `toolbarbutton-1 purili-pill ${iconClass}`;
      return b;
    };
    this.torButton = button("purili-tor-button", "purili-icon-route");
    this.torButton.setAttribute("aria-haspopup", "dialog");
    this.torButton.addEventListener("command", () => this.toggleRoute());
    const fresh = button("purili-fresh-button", "purili-icon-fresh");
    fresh.setAttribute("command", "cmd_newIdentity");
    doc.l10n.setAttributes(fresh, "purili-fresh");
    actions.append(this.torButton, fresh);
    doc.getElementById("PanelUI-button").before(actions);

    // Shown on the Connect screen in place of the tabs.
    const brand = this.el("div", { id: "purili-window-brand", l10n: this.withoutTor ? "purili-brand-without-tor" : "purili-brand" });
    doc.getElementById("TabsToolbar").prepend(brand);

    // Tor Browser's own confirmation is replaced by ours. If this listener
    // were ever missing, Tor Browser's dialog would still ask.
    this.win.addEventListener(
      "command",
      event => {
        if (event.target.id === "cmd_newIdentity" && !this.startingFresh) {
          event.preventDefault();
          event.stopImmediatePropagation();
          this.confirmFresh();
        }
      },
      true
    );
  }

  start() {
    const { win } = this;
    const observer = () => this.updateState();
    Services.obs.addObserver(observer, TorConnectTopics.StageChange);
    const progress = { onLocationChange: () => this.updateState() };
    win.gBrowser.addProgressListener(progress);
    for (const type of ["TabOpen", "TabClose", "TabSelect"]) {
      win.gBrowser.tabContainer.addEventListener(type, () =>
        win.setTimeout(() => this.updateState(), 0)
      );
    }
    win.addEventListener(
      "unload",
      () => {
        Services.obs.removeObserver(observer, TorConnectTopics.StageChange);
        win.gBrowser?.removeProgressListener(progress);
      },
      { once: true }
    );
    this.updateState();
  }

  get torIsManaged() {
    return LAUNCHER_MODE === "tor" && !TorConnect.enabled;
  }

  get withoutTor() {
    return this.doc.documentElement.getAttribute("purili-mode") === "without-tor";
  }

  updateState() {
    if (this.win.closed || !this.win.gBrowser) {
      return;
    }
    let state;
    if (this.withoutTor) {
      state = "off";
    } else if (!TorConnect.enabled) {
      state = this.torIsManaged ? "on" : "external";
    } else if (TorConnect.stageName === TorConnectStage.Bootstrapped) {
      state = "on";
    } else if (TorConnect.stageName === TorConnectStage.Bootstrapping) {
      state = "connecting";
    } else {
      state = "not-connected";
    }
    this.torButton.setAttribute("state", state);
    this.doc.l10n.setAttributes(this.torButton, `purili-tor-${state}`);

    // The Connect screen fills the window while it is the only tab. The
    // toolbars keep their size, so that the page area does not change.
    const { gBrowser } = this.win;
    this.doc.documentElement.toggleAttribute(
      "purili-connect-screen",
      gBrowser.tabs.length === 1 &&
        gBrowser.currentURI?.spec.startsWith("about:torconnect")
    );
  }

  /* Route panel */

  buildRoutePanel() {
    const { doc } = this;
    const panel = doc.createXULElement("panel");
    panel.id = "purili-route-panel";
    panel.setAttribute("type", "arrow");
    panel.setAttribute("role", "dialog");
    panel.setAttribute("orient", "vertical");
    panel.setAttribute("aria-labelledby", "purili-route-title");
    this.routeTitle = this.el("h1", { id: "purili-route-title" });
    this.routeList = this.el("ol");
    this.newRoute = this.el("button", { class: "purili-button", type: "button" }, this.el("span", {}));
    this.newRoute.addEventListener("click", () => {
      lazy.TorDomainIsolator.newCircuitForBrowser(this.win.gBrowser.selectedBrowser);
      panel.hidePopup();
    });
    this.withoutTorButton = this.el(
      "button",
      { class: "purili-off-link", type: "button" },
      this.icon("eye"),
      this.el("span", {})
    );
    this.withoutTorButton.addEventListener("click", () => {
      panel.hidePopup();
      this.openWithoutTor(this.currentHost());
    });
    panel.append(
      this.el("div", { class: "purili-route" }, this.routeTitle, this.routeList, this.newRoute, this.withoutTorButton)
    );
    doc.getElementById("mainPopupSet").append(panel);
    panel.addEventListener("popupshowing", () => this.torButton.setAttribute("open", "true"));
    panel.addEventListener("popuphidden", () => this.torButton.removeAttribute("open"));
    this.panel = panel;
  }

  /** The address of a website that could be opened without Tor, or null. */
  currentHost() {
    const uri = this.win.gBrowser.currentURI;
    if (!uri?.schemeIs("http") && !uri?.schemeIs("https")) {
      return null;
    }
    return uri.asciiHost.endsWith(".onion") ? null : uri.asciiHostPort;
  }

  toggleRoute() {
    if (this.withoutTor) {
      return;
    }
    const state = this.torButton.getAttribute("state");
    if (state === "not-connected" || state === "connecting") {
      lazy.TorConnectParent.open();
      return;
    }
    if (!this.panel) {
      this.buildRoutePanel();
    }
    this.fillRoute();
    this.panel.openPopup(this.torButton, "bottomright topright", 0, 6);
  }

  fillRoute() {
    const { gBrowser } = this.win;
    const browser = gBrowser.selectedBrowser;
    const web = ["http", "https"].includes(browser.currentURI?.scheme);
    const domain = web ? lazy.TorDomainIsolator.getDomainForBrowser(browser) : null;
    const nodes = domain
      ? (lazy.TorDomainIsolator.getCircuits(
          browser,
          domain,
          browser.contentPrincipal.originAttributes.userContextId
        )[0] ?? [])
      : [];
    const onion = !!domain?.endsWith(".onion");
    const text = (l10n, args) => (args ? { l10n, args } : { l10n });
    const row = (kind, title, detail, tooltip) => {
      const span = (cls, value) =>
        typeof value === "string"
          ? this.el("span", { class: cls }, value)
          : this.el("span", { class: cls, ...value });
      const li = this.el("li", { class: kind }, span("name", title), span("detail", detail));
      if (tooltip) {
        li.setAttribute("title", tooltip);
      }
      return li;
    };

    const rows = [row("you", text("purili-route-you"), text("purili-route-you-detail"))];
    const plain = ["purili-route-first", "purili-route-middle", "purili-route-last"];
    nodes.forEach((node, i) => {
      if (node.bridgeType !== null) {
        rows.push(row("relay", text("purili-route-bridge"), text("purili-route-bridge-detail")));
        return;
      }
      const country = node.regionCode
        ? Services.intl.getRegionDisplayNames(undefined, [node.regionCode])[0]
        : text("purili-route-unknown");
      const place =
        nodes.length === 3 && !onion
          ? text(plain[i])
          : text("purili-route-onion-relay", { number: i + 1 });
      rows.push(row("relay", country, place, node.ipAddrs.join(", ")));
    });
    if (!nodes.length) {
      for (const id of ["first", "second", "third"]) {
        rows.push(
          row("relay", text(`purili-connect-${id}`), text(`purili-connect-${id}-detail`))
        );
      }
    } else if (onion) {
      rows.push(row("relay", text("purili-route-onion"), text("purili-route-onion-detail")));
    }
    const secure = browser.currentURI?.schemeIs("https") || onion;
    rows.push(
      nodes.length
        ? row("site", this.win.TorUIUtils.shortenOnionAddress(domain), text(secure ? "purili-route-encrypted" : "purili-route-unencrypted"))
        : row("site", text("purili-route-website"), text("purili-route-none-detail"))
    );
    this.routeList.replaceChildren(...rows);
    this.doc.l10n.setAttributes(
      this.routeTitle,
      nodes.length ? "purili-route-title" : "purili-route-title-none"
    );
    this.doc.l10n.setAttributes(this.newRoute.lastChild, "purili-route-new");
    this.doc.l10n.setAttributes(this.withoutTorButton.lastChild, "purili-route-without-tor");
    this.newRoute.hidden = !nodes.length;
    this.withoutTorButton.hidden = !this.currentHost();
  }

  /**
   * Ask the program outside the browser to open a window without Tor. It asks
   * the person to confirm, because a hacked browser could answer its own
   * dialog. This only passes on the click.
   */
  openWithoutTor(host) {
    if (!Services.obs.enumerateObservers(WITHOUT_TOR_TOPIC).hasMoreElements()) {
      this.dialog({
        title: "purili-unavailable-title",
        body: "purili-unavailable-body",
        accept: "purili-ok",
      });
      return;
    }
    Services.obs.notifyObservers(
      { wrappedJSObject: { window: this.win, host } },
      WITHOUT_TOR_TOPIC
    );
  }

  /* Dialogs */

  /** Show a dialog and resolve with whether the person accepted it. */
  dialog({ title, body, content = [], accept, cancel, dismissable = true, onOpen }) {
    return new Promise(resolve => {
      const acceptButton = this.el("button", { class: "purili-button primary", type: "button", l10n: accept });
      const buttons = this.el("div", { class: "purili-buttons" }, acceptButton);
      const dialog = this.el(
        "dialog",
        { class: "purili-dialog", "aria-labelledby": "purili-dialog-title" },
        this.el("h1", { id: "purili-dialog-title", l10n: title }),
        this.el("p", { l10n: body }),
        ...content,
        buttons
      );
      let accepted = false;
      acceptButton.addEventListener("click", () => {
        accepted = true;
        dialog.close();
      });
      if (cancel) {
        const cancelButton = this.el("button", { class: "purili-button", type: "button", l10n: cancel });
        cancelButton.addEventListener("click", () => dialog.close());
        buttons.append(cancelButton);
      }
      dialog.addEventListener("cancel", event => {
        if (!dismissable) {
          event.preventDefault();
        }
      });
      dialog.addEventListener("close", () => {
        dialog.remove();
        resolve(accepted);
      });
      this.doc.body.append(dialog);
      onOpen?.({ dialog, acceptButton });
      dialog.showModal();
      (dialog.querySelector("input:checked") ?? acceptButton).focus();
    });
  }

  async confirmFresh() {
    if (this.doc.querySelector(".purili-dialog")) {
      return;
    }
    let count = 0;
    for (const win of lazy.BrowserWindowTracker.orderedWindows) {
      count += win.gBrowser?.tabs.length ?? 0;
    }
    const item = (icon, props) => this.el("li", {}, this.icon(icon), this.el("span", props));
    const accepted =
      !Services.prefs.getBoolPref(CONFIRM_FRESH_PREF, true) ||
      (await this.dialog({
        title: "purili-fresh-title",
        body: "purili-fresh-body",
        content: [
          this.el(
            "ul",
            { class: "purili-facts" },
            item("close", { l10n: "purili-fresh-tabs", args: { count } }),
            item("fresh", { l10n: "purili-fresh-erase" }),
            item("route", { l10n: "purili-fresh-route" }),
            item("download", { l10n: "purili-fresh-downloads" })
          ),
        ],
        accept: "purili-fresh-accept",
        cancel: "purili-cancel",
      }));
    if (!accepted) {
      return;
    }
    // Tor Browser's New Identity does the work. It reads the preference before
    // it first waits, so its own question is skipped for this call only.
    const had = Services.prefs.prefHasUserValue(CONFIRM_FRESH_PREF);
    const before = Services.prefs.getBoolPref(CONFIRM_FRESH_PREF, true);
    Services.prefs.setBoolPref(CONFIRM_FRESH_PREF, false);
    try {
      this.win.NewIdentityButton.onCommand();
    } finally {
      if (had) {
        Services.prefs.setBoolPref(CONFIRM_FRESH_PREF, before);
      } else {
        Services.prefs.clearUserPref(CONFIRM_FRESH_PREF);
      }
    }
  }

  /** Ask once for the security level. The levels are Tor Browser's own. */
  async askSecurityLevel() {
    const options = ["standard", "safer", "safest"].map(level => {
      const input = this.el("input", { type: "radio", name: "purili-level", value: level });
      input.checked = level === "standard";
      return this.el(
        "label",
        {},
        input,
        this.el("span", { class: "name", l10n: `purili-level-${level}` }),
        this.el("span", { class: "detail", l10n: `purili-level-${level}-detail` })
      );
    });
    let level = "standard";
    await this.dialog({
      title: "purili-level-title",
      body: "purili-level-body",
      content: [
        this.el("div", { class: "purili-levels", role: "radiogroup", "aria-labelledby": "purili-dialog-title" }, ...options),
        this.el("p", { class: "note", l10n: "purili-level-note" }),
      ],
      accept: "purili-level-continue",
      dismissable: false,
      onOpen: ({ dialog, acceptButton }) => {
        dialog.classList.add("wide");
        dialog.addEventListener("change", event => {
          level = event.target.value;
          this.doc.l10n.setAttributes(
            acceptButton,
            level === "standard" ? "purili-level-continue" : "purili-level-restart"
          );
        });
      },
    });
    Services.prefs.setBoolPref(LEVEL_ASKED_PREF, true);
    if (level !== "standard") {
      lazy.SecurityLevelPrefs.setSecurityLevelBeforeRestart(level);
      Services.startup.quit(Services.startup.eAttemptQuit | Services.startup.eRestart);
    }
  }
}

/**
 * The frame around the page area.
 *
 * Websites can see the size of the page area, which Tor Browser rounds down to
 * fixed steps. The frame may only use space that the rounding leaves over, so
 * the page area is always as large as Tor Browser would make it in that window.
 */
class PageFrame {
  static SIDES = 24;
  static BOTTOM = 12;

  constructor(win) {
    this.win = win;
    this.root = win.document.documentElement;
    // Tor Browser picks a window's first size before any notification bar
    // shows, and then makes the window taller by the bar. Our style sheet
    // delays the first step, so keep the bar away until the size is known.
    this.root.setAttribute("purili-opening", "true");
  }

  /** The page area without our frame, before rounding. */
  measure() {
    const { width, height } = this.win.gBrowser.tabbox.getBoundingClientRect();
    return {
      width: width + (this.root.hasAttribute("purili-frame-sides") ? PageFrame.SIDES : 0),
      height: height + (this.root.hasAttribute("purili-frame-bottom") ? PageFrame.BOTTOM : 0),
    };
  }

  update() {
    if (this.root.hasAttribute("purili-opening")) {
      return; // Tor Browser has not picked the window's size yet.
    }
    const { width, height } = this.measure();
    const fits = (size, frame, isWidth) =>
      lazy.RFPHelper.steppedSize(size - frame, isWidth) === lazy.RFPHelper.steppedSize(size, isWidth);
    const fullscreen = this.root.hasAttribute("inFullscreen") || this.root.hasAttribute("inDOMFullscreen");
    this.root.toggleAttribute("purili-frame-sides", !fullscreen && fits(width, PageFrame.SIDES, true));
    this.root.toggleAttribute("purili-frame-bottom", !fullscreen && fits(height, PageFrame.BOTTOM, false));
  }

  async start() {
    const { win } = this;
    const update = () => this.update();
    // Runs before the page is laid out again, so websites never see a step.
    win.addEventListener("resize", update);
    new win.ResizeObserver(update).observe(win.gBrowser.tabbox);

    try {
      await this.makeRoom();
    } finally {
      this.root.removeAttribute("purili-opening");
      this.update();
    }
  }

  /** Make a new window larger by the notification bar and the frame. */
  async makeRoom() {
    const { win, root } = this;
    const nextFrame = () => new Promise(resolve => win.requestAnimationFrame(resolve));
    // Until its first paint, a window can still have a tiny provisional size.
    await win.delayedStartupPromise;
    // Tor Browser adds this class right after it has rounded the window.
    for (let i = 0; i < 120 && !win.gBrowser.tabbox.classList.contains("letterboxing"); i++) {
      await nextFrame();
    }
    const isRounded = () => {
      const { width, height } = this.measure();
      return (
        lazy.RFPHelper.steppedSize(width, true) === width &&
        lazy.RFPHelper.steppedSize(height, false) === height
      );
    };
    // That rounding can still be on its way to the window manager.
    for (let i = 0; i < 12 && !win.closed && !isRounded(); i++) {
      await new Promise(resolve => win.setTimeout(resolve, 50));
    }
    if (win.closed || win.windowState !== win.STATE_NORMAL || !isRounded()) {
      return;
    }
    root.removeAttribute("purili-opening");
    const bar = Math.ceil(win.document.getElementById("notifications-toolbar").getBoundingClientRect().height);
    root.setAttribute("purili-opening", "true");
    const room = (available, outer, frame) => (outer + frame <= available ? frame : 0);
    const wider = room(win.screen.availWidth, win.outerWidth, PageFrame.SIDES);
    const taller = bar + room(win.screen.availHeight, win.outerHeight + bar, PageFrame.BOTTOM);
    const target = [win.outerWidth + wider, win.outerHeight + taller];
    // A window manager that is still placing the window can drop the request,
    // or undo it a moment later. Go on when the size has held for a while.
    for (let i = 0, held = 0; i < 20 && held < 4 && !win.closed; i++) {
      if (win.outerWidth === target[0] && win.outerHeight === target[1]) {
        held++;
        root.removeAttribute("purili-opening");
        this.update();
      } else {
        held = 0;
        win.resizeTo(...target);
      }
      await new Promise(resolve => win.setTimeout(resolve, 60));
    }
  }
}

let startedOnce = false;

export const PuriliWindow = {
  /** Before the first paint, and before the tab strip exists. */
  prepare(win) {
    if (!win.toolbar.visible) {
      return; // Pop-ups keep Tor Browser's plain toolbar.
    }
    const ui = new PuriliWindowUI(win);
    windows.set(win, ui);
    ui.frame = new PageFrame(win);
    if (LAUNCHER_MODE === "without-tor") {
      win.document.documentElement.setAttribute("purili-mode", LAUNCHER_MODE);
    }
    ui.buildToolbar();
  },

  init(win) {
    const ui = windows.get(win);
    if (!ui) {
      return;
    }
    ui.start();
    ui.frame.start().catch(console.error);
    if (startedOnce) {
      return;
    }
    startedOnce = true;
    ChromeUtils.registerWindowActor("PuriliStart", {
      parent: { esModuleURI: "chrome://purili/content/PuriliStartParent.sys.mjs" },
      child: {
        esModuleURI: "chrome://purili/content/PuriliStartChild.sys.mjs",
        events: {
          DOMContentLoaded: {},
          PuriliSeeRoute: { wantUntrusted: true },
          PuriliOpenWithoutTor: { wantUntrusted: true },
        },
      },
      matches: ["about:tor"],
    });
    if (
      !ui.withoutTor &&
      !Services.prefs.getBoolPref(LEVEL_ASKED_PREF, false) &&
      lazy.SecurityLevelPrefs.securityLevelSummary === "standard"
    ) {
      ui.askSecurityLevel();
    }
    this.matchSearchToLevel().catch(console.error);
  },

  /** The window's Purili UI, for the start page's actor. */
  get: win => windows.get(win),

  /**
   * Purili search needs scripts, which Safest turns off. Use DuckDuckGo at that
   * level, and go back to Purili when the person leaves it.
   */
  async matchSearchToLevel() {
    const pref = "purili.search.switched_for_safest";
    const switched = Services.prefs.getBoolPref(pref, false);
    const safest = lazy.SecurityLevelPrefs.securityLevel === "safest";
    if (safest === switched) {
      return;
    }
    await lazy.SearchService.init();
    const current = await lazy.SearchService.getDefault();
    const [from, to] = safest ? ["purili", "ddg"] : ["ddg", "purili"];
    if (current.id === from) {
      const engine = lazy.SearchService.getEngineById(to);
      await lazy.SearchService.setDefault(engine, lazy.SearchService.CHANGE_REASON.UNKNOWN);
      await lazy.SearchService.setDefaultPrivate(engine, lazy.SearchService.CHANGE_REASON.UNKNOWN);
    }
    Services.prefs.setBoolPref(pref, safest);
  },
};
