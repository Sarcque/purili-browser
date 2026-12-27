/* Fetches a page's media the way the page would, checks what it is, and puts it
 * in the downloads folder and the downloads list. */

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  Downloads: "resource://gre/modules/Downloads.sys.mjs",
  E10SUtils: "resource://gre/modules/E10SUtils.sys.mjs",
  FileUtils: "resource://gre/modules/FileUtils.sys.mjs",
  NetUtil: "resource://gre/modules/NetUtil.sys.mjs",
  PrivateBrowsingUtils: "resource://gre/modules/PrivateBrowsingUtils.sys.mjs",
});

const SCHEMES = ["http", "https", "data", "blob"];
const AT_ONCE = 3;
// What the browser sends when it plays a file.
const ACCEPT = {
  video: "video/webm,video/ogg,video/*;q=0.9,application/ogg;q=0.7,audio/*;q=0.6,*/*;q=0.5",
  audio: "audio/webm,audio/ogg,audio/wav,audio/*;q=0.9,application/ogg;q=0.7,video/*;q=0.6,*/*;q=0.5",
};

/**
 * The ending that fits the first bytes of a file, or null when it isn't an
 * image, video or sound. The website's name and type for it are never trusted:
 * otherwise a page could offer a program as a picture.
 */
export function endingFor(bytes, contentType) {
  const text = String.fromCharCode(...bytes.subarray(0, 1024));
  const at = (offset, word) => text.startsWith(word, offset);
  if (at(0, "\xff\xd8\xff")) return ".jpg";
  if (at(0, "\x89PNG\r\n\x1a\n")) return ".png";
  if (at(0, "GIF8")) return ".gif";
  if (at(0, "RIFF")) {
    return { WEBP: ".webp", "WAVE": ".wav", "AVI ": ".avi" }[text.slice(8, 12)] ?? null;
  }
  if (at(4, "ftyp")) {
    const brand = text.slice(8, 12);
    if (/^avi[fs]/.test(brand)) return ".avif";
    if (/^(hei[cxms]|hev[cxms])/.test(brand)) return ".heic";
    if (brand === "mif1" || brand === "msf1") {
      return /avi[fs]/.test(text.slice(16, 64)) ? ".avif" : ".heic";
    }
    if (/^M4[AB]/.test(brand)) return ".m4a";
    return brand === "qt  " ? ".mov" : ".mp4";
  }
  if (at(0, "\x1a\x45\xdf\xa3")) return text.includes("webm") ? ".webm" : ".mkv";
  if (at(0, "OggS")) {
    if (text.includes("theora")) return ".ogv";
    return text.includes("OpusHead") ? ".opus" : ".ogg";
  }
  if (at(0, "fLaC")) return ".flac";
  if (at(0, "ID3")) return ".mp3";
  if (at(0, "\xff\x0a") || at(0, "\0\0\0\x0cJXL ")) return ".jxl";
  if (at(0, "II*\0") || at(0, "MM\0*")) return ".tiff";
  const type = contentType.toLowerCase();
  // These start with too little to go on, so the website's type must agree.
  if (at(0, "BM") && type.startsWith("image/")) return ".bmp";
  if (at(0, "\0\0\x01\0") && type.startsWith("image/")) return ".ico";
  if (bytes[0] === 0xff && (bytes[1] & 0xe0) === 0xe0 && type.startsWith("audio/")) {
    return (bytes[1] & 0x06) === 0 ? ".aac" : ".mp3";
  }
  if (type === "image/svg+xml" && /^(\xef\xbb\xbf)?\s*</.test(text)) return ".svg";
  return null;
}

/** A safe file name without its ending. */
export function baseName(url, fallback) {
  let name = "";
  const uri = URL.parse(url);
  if (uri && uri.protocol.startsWith("http")) {
    name = uri.pathname.split("/").at(-1);
    try {
      name = decodeURIComponent(name);
    } catch {}
  }
  name = Cc["@mozilla.org/mime;1"]
    .getService(Ci.nsIMIMEService)
    .validateFileNameForSaving(name, "", Ci.nsIMIMEService.VALIDATE_SANITIZE_ONLY);
  const short = [...name.replace(/\.[^.]*$/, "")].slice(0, 60).join("");
  return short.replace(/^[\s.]+|[\s.]+$/g, "") || fallback;
}

/** The website's name, for file and folder names. */
export function siteName(uri) {
  try {
    const host = uri.displayHost.replace(/^www\./, "");
    // An onion address is too long to read and would fill the name.
    return host.endsWith(".onion") && host.length > 30 ? host.slice(0, 10) + "….onion" : host;
  } catch {
    return "";
  }
}

export const downloadsFolder = () => lazy.Downloads.getPreferredDownloadsDirectory();

/** Put a finished file in the downloads list, where opening it is guarded. */
export async function listDownload(browser, path, url) {
  const isPrivate = lazy.PrivateBrowsingUtils.isBrowserPrivate(browser);
  const download = await lazy.Downloads.createDownload({
    source: { url, isPrivate },
    target: path,
  });
  download.succeeded = true;
  download.stopped = true;
  download.startTime = new Date();
  await download.refresh();
  const list = await lazy.Downloads.getList(
    isPrivate ? lazy.Downloads.PRIVATE : lazy.Downloads.PUBLIC
  );
  await list.add(download);
}

/** What a request for one item needs, taken from the frame that showed it. */
export class Source {
  constructor(global) {
    this.principal = global.documentPrincipal;
    this.cookieJarSettings = global.cookieJarSettings;
    this.browserId = global.browsingContext.top.browserId;
  }

  allows(url) {
    try {
      const uri = Services.io.newURI(url);
      if (!SCHEMES.includes(uri.scheme)) {
        return false;
      }
      Services.scriptSecurityManager.checkLoadURIWithPrincipal(
        this.principal,
        uri,
        Ci.nsIScriptSecurityManager.STANDARD
      );
      return true;
    } catch {
      return false;
    }
  }

  /** The same kind of request that the page made for it. */
  channel(item) {
    const { nsILoadInfo, nsIContentPolicy, nsIRequest } = Ci;
    const picture = item.kind === "image";
    const cors = item.cors !== null;
    let securityFlags = cors
      ? nsILoadInfo.SEC_REQUIRE_CORS_INHERITS_SEC_CONTEXT
      : nsILoadInfo.SEC_ALLOW_CROSS_ORIGIN_INHERITS_SEC_CONTEXT;
    if (cors) {
      securityFlags |=
        item.cors === "use-credentials"
          ? nsILoadInfo.SEC_COOKIES_INCLUDE
          : nsILoadInfo.SEC_COOKIES_SAME_ORIGIN;
    }
    const channel = lazy.NetUtil.newChannel({
      uri: item.url,
      loadingPrincipal: this.principal,
      triggeringPrincipal: this.principal,
      securityFlags,
      contentPolicyType: picture
        ? nsIContentPolicy.TYPE_INTERNAL_IMAGE
        : item.kind === "video"
          ? nsIContentPolicy.TYPE_INTERNAL_VIDEO
          : nsIContentPolicy.TYPE_INTERNAL_AUDIO,
    });
    channel.loadInfo.cookieJarSettings = this.cookieJarSettings;
    // Use the copy that the page loaded, even if it is old.
    channel.loadFlags |= nsIRequest.LOAD_FROM_CACHE | nsIRequest.LOAD_BACKGROUND;
    if (channel instanceof Ci.nsIHttpChannel) {
      channel.referrerInfo = lazy.E10SUtils.deserializeReferrerInfo(item.referrer);
      channel.browserId = this.browserId;
      if (picture) {
        channel.QueryInterface(Ci.nsISupportsPriority).priority = Ci.nsISupportsPriority.PRIORITY_LOW;
        channel.QueryInterface(Ci.nsIClassOfService).incremental = true;
      } else {
        channel.setRequestHeader("Accept", ACCEPT[item.kind], false);
        channel.setRequestHeader("Range", "bytes=0-", false);
        channel.setRequestHeader("Accept-Encoding", "identity", false);
      }
    }
    return channel;
  }

  /** Whether the browser still has the file, so that nothing has to be sent. */
  async cached(item) {
    if (!/^https?:/.test(item.url)) {
      return true;
    }
    // Requests without cookies are kept apart from the others.
    return (await this.#inCache(item, false)) || (item.cors !== null && this.#inCache(item, true));
  }

  #inCache(item, anonymous) {
    const attributes = {
      ...this.principal.originAttributes,
      partitionKey: this.cookieJarSettings.partitionKey,
    };
    const storage = Services.cache2.diskCacheStorage(
      Services.loadContextInfo.custom(anonymous, attributes)
    );
    const { promise, resolve } = Promise.withResolvers();
    storage.asyncOpenURI(
      Services.io.newURI(item.url.split("#")[0]),
      "",
      Ci.nsICacheStorage.OPEN_READONLY | Ci.nsICacheStorage.OPEN_SECRETLY,
      {
        onCacheEntryCheck: () => Ci.nsICacheEntryOpenCallback.ENTRY_WANTED,
        onCacheEntryAvailable(entry) {
          let ready = false;
          try {
            const head = entry.getMetaDataElement("response-head");
            // Media that was played from the start is kept as a "206" answer.
            const size = /^content-range: *bytes 0-\d+\/(\d+)/im.exec(head)?.[1];
            ready = / 206/.test(head.split("\n")[0])
              ? entry.dataSize === Number(size)
              : entry.dataSize > 0 && /^HTTP\/[\d.]+ 200/.test(head);
          } catch {}
          resolve(ready);
        },
      }
    );
    return promise;
  }
}

/** Whether an answer holds the complete file. */
function isWhole(request) {
  if (request.responseStatus === 200) {
    return true;
  }
  if (request.responseStatus !== 206) {
    return false;
  }
  const [, last, size] =
    /^bytes 0-(\d+)\/(\d+)$/.exec(request.getResponseHeader("Content-Range")) ?? [];
  return !!size && Number(last) + 1 === Number(size);
}

async function newFolder(parent, name) {
  for (let i = 1; ; i++) {
    const path = PathUtils.join(parent, i === 1 ? name : `${name} (${i})`);
    if (!(await IOUtils.exists(path))) {
      await IOUtils.makeDirectory(path, { permissions: 0o700 });
      return path;
    }
  }
}

/** Fetch one item into a new file in the folder, and return its path. */
async function saveOne(item, folder, signal, onBytes) {
  signal.throwIfAborted();
  const part = await IOUtils.createUniqueFile(folder, ".purili-saving.part", 0o600);
  try {
    const channel = item.source.channel(item);
    const saver = Cc[
      "@mozilla.org/network/background-file-saver;1?mode=streamlistener"
    ].createInstance(Ci.nsIBackgroundFileSaver);
    const saved = Promise.withResolvers();
    saver.observer = {
      onTargetChange() {},
      onSaveComplete: (_saver, status) =>
        Components.isSuccessCode(status)
          ? saved.resolve()
          : saved.reject(new Error(`saving failed: ${status.toString(16)}`)),
    };
    saver.setTarget(new lazy.FileUtils.File(part), false);
    const listener = saver.QueryInterface(Ci.nsIStreamListener);
    const abort = () => channel.cancel(Cr.NS_BINDING_ABORTED);
    signal.addEventListener("abort", abort, { once: true });
    let type = "";
    let bytes = 0;
    let expected = -1;
    try {
      channel.asyncOpen({
        QueryInterface: ChromeUtils.generateQI(["nsIStreamListener"]),
        onStartRequest(request) {
          listener.onStartRequest(request);
          try {
            type = request.QueryInterface(Ci.nsIChannel).contentType;
          } catch {}
          if (request instanceof Ci.nsIHttpChannel && Components.isSuccessCode(request.status)) {
            if (!isWhole(request)) {
              request.cancel(Cr.NS_ERROR_FILE_NOT_FOUND);
            } else if (!request.contentEncodings?.hasMore()) {
              expected = request.contentLength;
            }
          }
        },
        onDataAvailable(request, stream, offset, count) {
          listener.onDataAvailable(request, stream, offset, count);
          bytes += count;
          onBytes(count);
        },
        onStopRequest(request, status) {
          listener.onStopRequest(request, status);
          if (Components.isSuccessCode(status) && expected >= 0 && bytes !== expected) {
            status = Cr.NS_ERROR_NET_PARTIAL_TRANSFER;
          }
          saver.finish(status);
        },
      });
    } catch (error) {
      saver.finish(Cr.NS_ERROR_FAILURE);
      saved.promise.catch(() => {});
      throw error;
    }
    await saved.promise.finally(() => signal.removeEventListener("abort", abort));
    signal.throwIfAborted();
    const ending = endingFor(await IOUtils.read(part, { maxBytes: 1024 }), type);
    if (!ending) {
      throw new Error("not an image, video or sound");
    }
    const path = await IOUtils.createUniqueFile(
      folder,
      baseName(item.url, item.kind) + ending,
      0o600
    );
    await IOUtils.move(part, path);
    return path;
  } catch (error) {
    await IOUtils.remove(part, { ignoreAbsent: true });
    throw error;
  }
}

/**
 * Save items, a few at a time. Resolves with the saved paths and the number of
 * failures. After an abort, files that were already finished stay.
 */
export async function saveAll({ items, browser, signal, onProgress }) {
  const site = siteName(browser.currentURI);
  const page = browser.currentURI.specIgnoringRef;
  let folder = await downloadsFolder();
  if (items.length > 1) {
    folder = await newFolder(folder, site ? `Saved from ${site}` : "Saved");
  }
  const waiting = [...items];
  const paths = [];
  let failed = 0;
  let thumbnails = 0;
  let bytes = 0;
  const report = () => onProgress({ done: paths.length + failed, bytes });
  const worker = async () => {
    while (waiting.length && !signal.aborted) {
      let item = waiting.shift();
      const save = () =>
        saveOne(item, folder, signal, count => {
          bytes += count;
          report();
        });
      try {
        let path;
        try {
          path = await save();
        } catch (error) {
          if (signal.aborted || !item.thumbnail) {
            throw error;
          }
          // The link led to a web page or nowhere. The small one is better
          // than nothing.
          item = item.thumbnail;
          path = await save();
          thumbnails++;
        }
        paths.push(path);
        await listDownload(browser, path, /^https?:/.test(item.url) ? item.url : page);
      } catch (error) {
        if (!signal.aborted) {
          failed++;
          console.error("Purili couldn't save a file:", error);
        }
      }
      report();
    }
  };
  await Promise.all(Array.from({ length: AT_ONCE }, worker));
  if (!paths.length && items.length > 1) {
    await IOUtils.remove(folder, { ignoreAbsent: true }).catch(console.error);
  }
  return { paths, failed, thumbnails };
}
