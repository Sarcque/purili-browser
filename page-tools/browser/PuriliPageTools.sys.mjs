/* The "Save from this page" button: screenshots, and saving images, video and
 * sound in one go. */

import { PuriliWindow } from "chrome://purili/content/PuriliWindow.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  baseName: "chrome://purili/content/page-tools/PuriliSaver.sys.mjs",
  capture: "chrome://purili/content/page-tools/PuriliScreenshot.sys.mjs",
  chooseArea: "chrome://purili/content/page-tools/PuriliScreenshot.sys.mjs",
  copyScreenshot: "chrome://purili/content/page-tools/PuriliScreenshot.sys.mjs",
  DownloadsCommon: "moz-src:///browser/components/downloads/DownloadsCommon.sys.mjs",
  FileUtils: "resource://gre/modules/FileUtils.sys.mjs",
  replaceFirefoxNames: "chrome://purili/content/page-tools/PuriliScreenshot.sys.mjs",
  saveAll: "chrome://purili/content/page-tools/PuriliSaver.sys.mjs",
  saveScreenshot: "chrome://purili/content/page-tools/PuriliScreenshot.sys.mjs",
  Source: "chrome://purili/content/page-tools/PuriliSaver.sys.mjs",
});

const FOLDER = "chrome://purili/content/page-tools/";
const SMALL = 100;
const SVG = "http://www.w3.org/2000/svg";
const ICONS = {
  visible: "M3 6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 9h18",
  whole: "M6 3h12v18H6zM9.5 9.5 12 7l2.5 2.5M9.5 14.5 12 17l2.5-2.5M12 7v10",
  area: "M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M12 9v6M9 12h6",
  image: "M4 5h16v14H4zM4 16l4.5-4.5 4 4 3-3L20 17M15.5 9.2h.01",
  video: "M4 5h16v14H4zM10 9v6l5-3z",
  audio: "M9 17.5V6l10-2v11.5M9 17.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM19 15.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z",
};

class PageTools {
  constructor(win, ui) {
    this.win = win;
    this.doc = win.document;
    this.el = ui.el.bind(ui);
    this.withoutTor = () => ui.withoutTor;
    this.doc.l10n.addResourceIds(["purili-page-tools.ftl"]);
    win.windowUtils.loadSheetUsingURIString(FOLDER + "page-tools.css", win.windowUtils.AUTHOR_SHEET);

    const button = this.doc.createXULElement("toolbarbutton");
    button.id = "purili-tools-button";
    button.className = "toolbarbutton-1 purili-pill purili-icon-save";
    button.setAttribute("aria-haspopup", "dialog");
    this.doc.l10n.setAttributes(button, "purili-tools-button");
    button.addEventListener("command", () => this.open());
    this.doc.getElementById("purili-actions").prepend(button);
    this.button = button;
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

  textButton(l10n, action, primary = false) {
    const button = this.el("button", {
      class: `purili-button${primary ? " primary" : ""}`,
      type: "button",
      l10n,
    });
    button.addEventListener("click", action);
    return button;
  }

  /* Panel */

  open() {
    if (!this.panel) {
      const panel = this.doc.createXULElement("panel");
      panel.id = "purili-tools-panel";
      for (const [name, value] of Object.entries({
        type: "arrow",
        role: "dialog",
        orient: "vertical",
        "aria-labelledby": "purili-tools-title",
      })) {
        panel.setAttribute(name, value);
      }
      this.content = this.el("div", { class: "purili-tools" });
      panel.append(this.content);
      this.doc.getElementById("mainPopupSet").append(panel);
      panel.addEventListener("popupshowing", () => this.button.setAttribute("open", "true"));
      panel.addEventListener("popuphidden", () => {
        this.button.removeAttribute("open");
        this.shot = null; // A finished screenshot isn't kept in memory.
        this.content.replaceChildren();
      });
      this.panel = panel;
    }
    this.showMenu();
    this.panel.openPopup(this.button, "bottomright topright", 0, 6);
  }

  title(l10n) {
    return this.el("h1", { id: "purili-tools-title", l10n });
  }

  showMenu() {
    const shot = (name, action) => {
      const button = this.el(
        "button",
        { type: "button", id: `purili-tools-${name}` },
        this.icon(name),
        this.el("span", { l10n: `purili-tools-${name}` })
      );
      button.addEventListener("click", action);
      return button;
    };
    const { currentURI } = this.win.gBrowser;
    const web = ["http", "https", "file"].some(scheme => currentURI.schemeIs(scheme));
    const media = this.el(
      "button",
      { type: "button", class: "purili-row", id: "purili-tools-media" },
      this.icon("image"),
      this.el("span", { l10n: "purili-tools-media" }),
      this.el("span", {
        class: "detail",
        l10n: web ? "purili-tools-media-detail" : "purili-tools-media-none",
      })
    );
    media.disabled = !web;
    media.addEventListener("click", () => {
      this.panel.hidePopup();
      this.chooseMedia().catch(console.error);
    });
    this.content.replaceChildren(
      this.title("purili-tools-title"),
      this.el("h2", { l10n: "purili-tools-screenshot" }),
      this.el(
        "div",
        { class: "purili-shots" },
        shot("visible", () => this.screenshot("visible")),
        shot("whole", () => this.screenshot("whole")),
        shot("area", () => {
          this.panel.hidePopup();
          lazy.chooseArea(this.win);
        })
      ),
      media
    );
  }

  /* Screenshots */

  async screenshot(which) {
    const browser = this.win.gBrowser.selectedBrowser;
    const status = this.el("p", { class: "status", role: "status", l10n: "purili-shot-working" });
    this.content.replaceChildren(this.title("purili-shot-title"), status);
    const mine = (this.shot = {});
    let result;
    let blob;
    try {
      result = await lazy.capture(browser, which);
      blob = await result.canvas.convertToBlob({ type: "image/png" });
    } catch (error) {
      console.error(error);
    }
    if (this.shot !== mine) {
      return; // The panel was closed, or another screenshot was started.
    }
    const back = this.textButton("purili-shot-back", () => this.showMenu());
    if (!blob) {
      this.doc.l10n.setAttributes(status, "purili-shot-failed");
      this.content.append(this.el("div", { class: "buttons" }, back));
      back.focus();
      return;
    }
    const preview = this.el("canvas", { class: "purili-shot" });
    const { width, height } = result.canvas;
    const scale = Math.min(1, 664 / width, 520 / height);
    preview.width = Math.max(1, Math.round(width * scale));
    preview.height = Math.max(1, Math.round(height * scale));
    preview.getContext("2d").drawImage(result.canvas, 0, 0, preview.width, preview.height);
    if (result.cut) {
      this.doc.l10n.setAttributes(status, "purili-shot-cut");
    } else {
      status.hidden = true;
    }
    const act = async (action, l10n) => {
      save.disabled = copy.disabled = true;
      try {
        await action(blob, browser);
        this.doc.l10n.setAttributes(status, l10n);
      } catch (error) {
        console.error(error);
        this.doc.l10n.setAttributes(status, "purili-shot-failed");
      }
      status.hidden = false;
      save.disabled = copy.disabled = false;
    };
    const save = this.textButton("purili-shot-save", () => act(lazy.saveScreenshot, "purili-shot-saved"), true);
    const copy = this.textButton("purili-shot-copy", () => act(lazy.copyScreenshot, "purili-shot-copied"));
    this.content.replaceChildren(
      this.title("purili-shot-title"),
      preview,
      status,
      this.el("div", { class: "buttons" }, save, copy)
    );
    save.focus();
  }

  /* Images, video and sound */

  /** Ask every frame of the page. A frame that has gone is left out. */
  async findMedia(browser) {
    const globals = browser.browsingContext
      .getAllBrowsingContextsInSubtree()
      .map(context => context.currentWindowGlobal)
      .filter(Boolean);
    const found = await Promise.all(
      globals.map(async global => {
        try {
          const actor = global.getActor("PuriliPageTools");
          const source = new lazy.Source(global);
          const items = await actor.sendQuery("Find");
          return items.map(item => ({ ...item, actor, source }));
        } catch {
          return [];
        }
      })
    );
    const seen = new Set();
    const items = [];
    let streamed = 0;
    for (const item of found.flat()) {
      if (item.streamed) {
        streamed++;
      } else if (!seen.has(item.url) && item.source.allows(item.url)) {
        seen.add(item.url);
        items.push(item);
      }
    }
    await Promise.all(
      items.map(async item => {
        item.cached = await item.source.cached(item).catch(() => false);
        if (item.full && item.source.allows(item.full.url)) {
          // Fetched as its own item, which knows its thumbnail as a fallback.
          item.big = { ...item, ...item.full, cors: null, thumbnail: item };
          item.big.cached = await item.source.cached(item.big).catch(() => false);
        } else {
          item.duplicate = false;
        }
        item.group = item.linked
          ? "linked"
          : item.kind === "image" && !item.big && item.width && Math.max(item.width, item.height) < SMALL
            ? "small"
            : item.kind;
      })
    );
    return { items, streamed };
  }

  async drawThumb(item, canvas) {
    const thumb = await item.actor.sendQuery("Thumb", { index: item.index });
    if (!thumb) {
      return false;
    }
    if (thumb.rect) {
      const { left, top, width, height } = thumb.rect;
      const picture = await item.actor.manager.drawSnapshot(
        new DOMRect(left, top, width, height),
        Math.min(1, 240 / Math.max(width, height)),
        "rgb(255,255,255)"
      );
      canvas.width = picture.width;
      canvas.height = picture.height;
      canvas.getContext("2d").drawImage(picture, 0, 0);
      picture.close();
      return true;
    }
    const pixels = new this.win.ImageData(
      new this.win.Uint8ClampedArray(thumb.pixels),
      thumb.width,
      thumb.height
    );
    canvas.width = thumb.width;
    canvas.height = thumb.height;
    canvas.getContext("2d").putImageData(pixels, 0, 0);
    return true;
  }

  card(item, onChange) {
    const box = this.el("input", { type: "checkbox" });
    const label = this.el("span", { class: "name" });
    const picture = this.el("span", { class: "picture" }, this.icon(item.kind));
    const detail = this.el("span", { class: "detail" });
    // Called again when the person switches between thumbnails and full size.
    item.describe = useFull => {
      const full = useFull && item.big;
      const name = lazy.baseName(full ? full.url : item.url, item.kind);
      this.doc.l10n.setAttributes(box, "purili-media-item", { name });
      label.textContent = name;
      item.card.title = name;
      if (full) {
        this.doc.l10n.setAttributes(detail, "purili-media-full-size");
      } else if (item.width && !item.background) {
        this.doc.l10n.setAttributes(detail, "purili-media-size", {
          width: String(item.width),
          height: String(item.height),
        });
      } else {
        detail.removeAttribute("data-l10n-id");
        detail.removeAttribute("data-l10n-args");
        detail.textContent = "";
      }
    };
    box.addEventListener("change", onChange);
    item.box = box;
    item.card = this.el("label", {}, box, picture, label, detail);
    // Drawn when it scrolls into view.
    item.draw = async () => {
      const canvas = this.el("canvas");
      if (await this.drawThumb(item, canvas).catch(() => false)) {
        picture.replaceChildren(canvas);
      }
    };
    return item.card;
  }

  async chooseMedia() {
    if (this.doc.querySelector(".purili-dialog")) {
      return;
    }
    const { doc, win } = this;
    const browser = win.gBrowser.selectedBrowser;
    const abort = new AbortController();
    const set = (element, l10n, args) => doc.l10n.setAttributes(element, l10n, args);
    const lede = this.el("p", { role: "status", l10n: "purili-media-looking" });
    const body = this.el("div", { style: "display: contents" });
    const cancel = this.textButton("purili-media-cancel", () => dialog.close());
    const buttons = this.el("div", { class: "purili-buttons" }, cancel);
    const heading = this.el("h1", { id: "purili-dialog-title", l10n: "purili-media-title" });
    const dialog = this.el(
      "dialog",
      { class: "purili-dialog purili-media", "aria-labelledby": "purili-dialog-title" },
      heading,
      lede,
      body,
      buttons
    );
    // "Start fresh" closes the window, and nothing may be fetched after that.
    const stop = () => abort.abort();
    win.addEventListener("unload", stop, { once: true });
    dialog.addEventListener("close", () => {
      stop();
      win.removeEventListener("unload", stop);
      dialog.remove();
    });
    doc.body.append(dialog);
    dialog.showModal();

    const { items, streamed } = await this.findMedia(browser);
    if (!dialog.open) {
      return;
    }
    const streamNote = this.el("p", {
      class: "note",
      l10n: "purili-media-streamed",
      args: { count: streamed },
    });
    streamNote.hidden = !streamed;
    if (!items.length) {
      set(lede, "purili-media-empty");
      lede.hidden = !!streamed;
      body.append(streamNote);
      return;
    }
    lede.hidden = true;

    const hasBig = items.some(item => item.big);
    let useFull = hasBig;
    const wanted = item => (useFull && item.big ? item.big : item);
    const shown = () => items.filter(item => !item.card.hidden);
    const chosen = () => shown().filter(item => item.box.checked);
    const note = this.el("p", { class: "note", role: "status" });
    const save = this.textButton("purili-media-save", () => run(), true);
    const all = this.el("input", { type: "checkbox" });
    const update = () => {
      const picked = chosen();
      const again = picked.filter(item => !wanted(item).cached).length;
      set(save, "purili-media-save", { count: picked.length });
      save.disabled = !picked.length;
      all.checked = !!picked.length && picked.length === shown().length;
      all.indeterminate = !!picked.length && !all.checked;
      note.style.visibility = picked.length ? "" : "hidden";
      if (!again) {
        set(note, "purili-media-nothing-new");
      } else {
        set(note, this.withoutTor() ? "purili-media-again-off" : "purili-media-again-tor", { count: again });
      }
    };
    all.addEventListener("change", () => {
      const { checked } = all;
      for (const item of shown()) {
        item.box.checked = checked;
      }
      update();
    });

    const grid = this.el("div", { class: "purili-grid" });
    const watcher = new win.IntersectionObserver(
      entries => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            watcher.unobserve(entry.target);
            items.find(item => item.card === entry.target)?.draw();
          }
        }
      },
      { root: grid, rootMargin: "200px" }
    );
    const groups = ["image", "video", "audio", "linked", "small"];
    items.sort((a, b) => groups.indexOf(a.group) - groups.indexOf(b.group));
    for (const item of items) {
      grid.append(this.card(item, update));
      watcher.observe(item.card);
    }
    const filters = this.el("div", { class: "purili-filters" });
    const present = groups.filter(group => items.some(item => item.group === group));
    const usual = present.filter(group => group !== "linked" && group !== "small");
    const counts = new Map();
    const showGroup = (group, visible) => {
      const inGroup = items.filter(i => i.group === group);
      for (const item of inGroup) {
        const show = visible && !(useFull && item.duplicate);
        if (show === item.card.hidden) {
          item.card.hidden = !show;
          item.box.checked = show;
        }
        item.describe(useFull);
      }
      set(counts.get(group).text, `purili-media-${group}`, {
        count: inGroup.filter(item => !(useFull && item.duplicate)).length,
      });
    };
    for (const group of present) {
      // Files that are only linked, and tiny images, are there but not chosen.
      const on = usual.length ? usual.includes(group) : true;
      const box = this.el("input", { type: "checkbox" });
      box.checked = on;
      box.addEventListener("change", () => {
        showGroup(group, box.checked);
        update();
      });
      const text = this.el("span");
      counts.set(group, { box, text });
      for (const item of items) {
        if (item.group === group) {
          item.card.hidden = true;
        }
      }
      showGroup(group, on);
      filters.append(this.el("label", {}, box, text));
    }
    filters.append(this.el("label", { class: "all" }, all, this.el("span", { l10n: "purili-media-all" })));
    const fullBox = this.el("input", { type: "checkbox", id: "purili-media-full" });
    fullBox.checked = useFull;
    fullBox.addEventListener("change", () => {
      useFull = fullBox.checked;
      for (const [group, { box }] of counts) {
        showGroup(group, box.checked);
      }
      update();
    });
    const fullRow = this.el(
      "label",
      { class: "purili-full" },
      fullBox,
      this.el("span", { l10n: "purili-media-full-switch" })
    );
    fullRow.hidden = !hasBig;
    body.append(filters, fullRow, grid, note, streamNote);
    buttons.prepend(save);
    update();
    save.focus();

    const run = async () => {
      const picked = chosen().map(wanted);
      watcher.disconnect();
      const total = picked.length;
      const bar = this.el("progress", { max: total, value: 0 });
      const size = this.el("p", { class: "note" });
      set(lede, "purili-media-progress", { done: 0, total });
      lede.hidden = false;
      body.replaceChildren(bar, size);
      const halt = this.textButton("purili-media-stop", stop);
      buttons.replaceChildren(halt);
      halt.focus();
      let result;
      try {
        result = await lazy.saveAll({
          items: picked,
          browser,
          signal: abort.signal,
          onProgress({ done, bytes }) {
            bar.value = done;
            set(lede, "purili-media-progress", { done, total });
            if (bytes > 1e6) {
              set(size, "purili-media-megabytes", { size: Math.round(bytes / 1e6) });
            }
          },
        });
      } catch (error) {
        console.error(error);
        result = { paths: [], failed: total, thumbnails: 0 };
      }
      if (!dialog.open || win.closed) {
        return;
      }
      const { paths, failed, thumbnails } = result;
      set(heading, "purili-media-done", { count: paths.length });
      set(lede, "purili-media-done-detail");
      // Only the Tor window's downloads list offers clean copies.
      lede.hidden = !paths.length || this.withoutTor();
      body.replaceChildren(
        ...Object.entries({ "purili-media-thumbnails": thumbnails, "purili-media-failed": failed })
          .filter(([, count]) => count)
          .map(([l10n, count]) => this.el("p", { class: "note", l10n, args: { count } }))
      );
      const done = this.textButton("purili-media-close", () => dialog.close(), true);
      buttons.replaceChildren(done);
      if (paths.length) {
        buttons.append(
          this.textButton("purili-media-show", () => {
            dialog.close();
            lazy.DownloadsCommon.showDownloadedFile(new lazy.FileUtils.File(paths[0]));
          })
        );
      }
      done.focus();
    };
  }
}

let startedOnce = false;

export const PuriliPageTools = {
  init(win) {
    const ui = PuriliWindow.get(win);
    if (!ui) {
      return; // Pop-ups have no Purili toolbar.
    }
    if (!startedOnce) {
      startedOnce = true;
      L10nRegistry.getInstance().registerSources([
        new L10nFileSource("purili-page-tools", "app", ["en-US"], FOLDER + "l10n/{locale}/"),
      ]);
      ChromeUtils.registerWindowActor("PuriliPageTools", {
        child: { esModuleURI: FOLDER + "PuriliPageToolsChild.sys.mjs" },
        allFrames: true,
        messageManagerGroups: ["browsers"],
      });
      lazy.replaceFirefoxNames();
    }
    new PageTools(win, ui);
  },
};
