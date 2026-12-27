/* Looks at a page for the page tools. It only reads: it must not add elements,
 * send events, scroll, or load anything, because the page could notice that. */

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  E10SUtils: "resource://gre/modules/E10SUtils.sys.mjs",
  setTimeout: "resource://gre/modules/Timer.sys.mjs",
});

const ReferrerInfo = Components.Constructor(
  "@mozilla.org/referrer-info;1",
  "nsIReferrerInfo"
);

const MAX_ITEMS = 1000;
const THUMB = 240;
const ENDINGS = {
  image: /\.(jpe?g|png|gif|webp|avif|jxl|heic|bmp|tiff?|svg)$/i,
  video: /\.(mp4|m4v|webm|mkv|mov|ogv)$/i,
  audio: /\.(mp3|m4a|aac|ogg|oga|opus|flac|wav)$/i,
};
// Where galleries that open a picture on top of the page keep its address.
const FULL_ATTRIBUTES = [
  "data-full", "data-full-src", "data-full-url", "data-fullsize", "data-original", "data-large",
  "data-large-src", "data-large_image", "data-zoom", "data-zoom-src", "data-zoom-image",
  "data-hires", "data-lightbox-src", "data-pswp-src", "data-mfp-src",
];
const PLAYLIST = /\.(m3u8|mpd)$/i;

function pathOf(url) {
  return URL.parse(url)?.pathname ?? "";
}

const keyOf = url => url.split("#")[0];

/** Whether an address looks like a picture, and not like a page about one. */
function isPicture(url) {
  const uri = URL.parse(url);
  return (
    !!uri &&
    (uri.protocol === "http:" || uri.protocol === "https:") &&
    ENDINGS.image.test(uri.pathname) &&
    // Such as /wiki/File:Tide.jpg, which is a web page.
    !uri.pathname.split("/").at(-1).includes(":")
  );
}

function referrerFor(element) {
  const referrer = new ReferrerInfo();
  referrer.initWithElement(element);
  return lazy.E10SUtils.serializeReferrerInfo(referrer);
}

export class PuriliPageToolsChild extends JSWindowActorChild {
  #elements = [];

  receiveMessage({ name, data }) {
    switch (name) {
      case "Size":
        return this.size();
      case "Find":
        return this.find();
      case "Thumb":
        return this.thumb(data.index);
    }
    return null;
  }

  /** The visible part and the whole page, in the page's own coordinates. */
  size() {
    const win = this.contentWindow;
    const barWidth = {};
    const barHeight = {};
    win.windowUtils.getScrollbarSize(false, barWidth, barHeight);
    const width = win.innerWidth - barWidth.value;
    const height = win.innerHeight - barHeight.value;
    return {
      visible: { left: win.scrollX, top: win.scrollY, width, height },
      whole: {
        left: win.scrollMinX,
        top: win.scrollMinY,
        width: win.scrollMaxX - win.scrollMinX + width,
        height: win.scrollMaxY - win.scrollMinY + height,
      },
    };
  }

  *walk(root) {
    for (const element of root.querySelectorAll("*")) {
      yield element;
      const shadow = element.openOrClosedShadowRoot;
      if (shadow && !shadow.isUAWidget?.()) {
        yield* this.walk(shadow);
      }
    }
  }

  /**
   * The bigger picture that a click on this one opens, or null. This only goes
   * by the page's own addresses: trying a link could do something, such as
   * sign the person out.
   */
  fullSize(element, url) {
    const link = element.closest("a[href]");
    const own = [link, element]
      .filter(Boolean)
      .flatMap(e => FULL_ATTRIBUTES.map(name => e.getAttribute(name)))
      .filter(Boolean)
      .map(value => URL.parse(value, element.baseURI)?.href);
    const full = [link?.href, ...own].find(
      address => typeof address === "string" && isPicture(address)
    );
    if (!full || keyOf(full) === keyOf(url)) {
      return null;
    }
    return { url: full, referrer: referrerFor(link ?? element) };
  }

  async find() {
    const { document: doc, contentWindow: win } = this;
    const items = new Map();
    this.#elements = [];

    const add = (element, kind, url, more = {}) => {
      if (!url || items.size >= MAX_ITEMS) {
        return;
      }
      const key = keyOf(url);
      const known = items.get(key);
      // The page itself showing a file says more than a link to it.
      if (known && !(known.linked && !more.linked)) {
        return;
      }
      const cors = element.crossOrigin ?? null;
      items.set(key, {
        index: this.#elements.length,
        kind,
        url,
        width: 0,
        height: 0,
        loaded: false,
        linked: false,
        streamed: false,
        cors: more.background ? null : cors,
        referrer: referrerFor(element),
        full: kind === "image" && !more.linked ? this.fullSize(element, url) : null,
        duplicate: false,
        ...more,
      });
      this.#elements.push({
        ref: Cu.getWeakReference(element),
        background: !!more.background,
      });
    };

    let count = 0;
    for (const e of this.walk(doc)) {
      if (++count % 1000 === 0) {
        // Let the page run, so that a long page doesn't freeze.
        await new Promise(resolve => lazy.setTimeout(resolve, 0));
      }
      if (win.HTMLImageElement.isInstance(e)) {
        add(e, "image", e.currentSrc || e.src, {
          width: e.naturalWidth,
          height: e.naturalHeight,
          loaded: e.naturalWidth > 0,
        });
      } else if (win.HTMLMediaElement.isInstance(e)) {
        const video = win.HTMLVideoElement.isInstance(e);
        const url =
          e.currentSrc || e.src || e.querySelector("source[src]")?.src || "";
        const streamed =
          !!e.srcObject || !!e.mozMediaSourceObject || PLAYLIST.test(pathOf(url));
        add(e, video ? "video" : "audio", url || (streamed ? "streamed:" : ""), {
          width: video ? e.videoWidth : 0,
          height: video ? e.videoHeight : 0,
          streamed,
        });
        if (video && e.poster) {
          add(e, "image", e.poster, { background: true, loaded: true });
        }
      } else if (win.HTMLInputElement.isInstance(e) && e.type === "image") {
        add(e, "image", e.src, { loaded: true });
      } else if (win.SVGImageElement.isInstance(e)) {
        add(e, "image", URL.parse(e.href.baseVal, e.baseURI)?.href, {
          background: true,
          loaded: true,
        });
      } else if (
        win.HTMLAnchorElement.isInstance(e) &&
        (e.protocol === "http:" || e.protocol === "https:")
      ) {
        for (const [kind, ending] of Object.entries(ENDINGS)) {
          if (ending.test(e.pathname)) {
            add(e, kind, e.href, { linked: true });
          }
        }
      }
      const style = win.getComputedStyle(e);
      for (const url of style?.getCSSImageURLs("background-image") ?? []) {
        const { width, height } = e.getBoundingClientRect();
        add(e, "image", url, {
          background: true,
          width: Math.round(width),
          height: Math.round(height),
          loaded: true,
        });
      }
    }
    // One picture is offered once: as its thumbnail's bigger version, or as
    // the big picture itself when the page shows that too.
    const taken = new Set();
    for (const item of [...items.values()]) {
      if (!item.full) {
        continue;
      }
      const key = keyOf(item.full.url);
      const shown = items.get(key);
      if (shown?.linked) {
        items.delete(key);
      }
      item.duplicate = taken.has(key) || (!!shown && !shown.linked);
      taken.add(key);
    }
    return [...items.values()];
  }

  /**
   * A small preview. Pixels, not an image file, so that the browser's own
   * process never decodes anything that came from a website.
   */
  thumb(index) {
    const found = this.#elements[index];
    const element = found?.ref.get();
    const win = this.contentWindow;
    if (!element?.isConnected) {
      return null;
    }
    const image = win.HTMLImageElement.isInstance(element);
    const video = win.HTMLVideoElement.isInstance(element);
    if (!found.background && !image && !video) {
      return null;
    }
    if (!found.background) {
      const width = image ? element.naturalWidth : element.videoWidth;
      const height = image ? element.naturalHeight : element.videoHeight;
      if (!width || !height || (video && element.readyState < 2)) {
        return null;
      }
      const scale = Math.min(1, THUMB / Math.max(width, height));
      const canvas = new OffscreenCanvas(
        Math.max(1, Math.round(width * scale)),
        Math.max(1, Math.round(height * scale))
      );
      const context = canvas.getContext("2d");
      context.drawImage(element, 0, 0, canvas.width, canvas.height);
      const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
      return { width: canvas.width, height: canvas.height, pixels: data.buffer };
    }
    const box = element.getBoundingClientRect();
    if (box.width < 1 || box.height < 1) {
      return null;
    }
    // The browser draws this part of the page itself.
    return {
      rect: {
        left: box.left + win.scrollX,
        top: box.top + win.scrollY,
        width: Math.min(box.width, 2000),
        height: Math.min(box.height, 2000),
      },
    };
  }
}
