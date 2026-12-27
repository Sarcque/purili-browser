/* Sends "open" and "show in folder" for downloads to the program outside the
 * network wall, which warns the person first. Nothing here is a protection by
 * itself: the wall already stops the browser from starting other apps. */

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  DownloadIntegration: "resource://gre/modules/DownloadIntegration.sys.mjs",
  DownloadsCommon:
    "moz-src:///browser/components/downloads/DownloadsCommon.sys.mjs",
  FileUtils: "resource://gre/modules/FileUtils.sys.mjs",
});

const TEMP_FOLDER = ".purili-opening";
const TIMEOUT_SECONDS = 30;

function ask(request) {
  const { promise, resolve } = Promise.withResolvers();
  const path = Services.env.get("PURILI_DOWNLOADS_SOCKET");
  if (!path) {
    return Promise.resolve("missing");
  }
  const transport = Cc["@mozilla.org/network/socket-transport-service;1"]
    .getService(Ci.nsISocketTransportService)
    .createUnixDomainTransport(new lazy.FileUtils.File(path));
  transport.setTimeout(Ci.nsISocketTransport.TIMEOUT_CONNECT, TIMEOUT_SECONDS);
  transport.setTimeout(
    Ci.nsISocketTransport.TIMEOUT_READ_WRITE,
    TIMEOUT_SECONDS
  );
  const bytes = new TextEncoder().encode(JSON.stringify(request) + "\n");
  const out = transport.openOutputStream(0, 0, 0);
  const binary = Cc["@mozilla.org/binaryoutputstream;1"].createInstance(
    Ci.nsIBinaryOutputStream
  );
  binary.setOutputStream(out);
  let answer = "";
  const pump = Cc["@mozilla.org/network/input-stream-pump;1"].createInstance(
    Ci.nsIInputStreamPump
  );
  pump.init(transport.openInputStream(0, 0, 0), 0, 0, true);
  pump.asyncRead({
    onStartRequest() {},
    onDataAvailable(_request, stream, _offset, count) {
      const reader = Cc["@mozilla.org/scriptableinputstream;1"].createInstance(
        Ci.nsIScriptableInputStream
      );
      reader.init(stream);
      answer += reader.read(count);
    },
    onStopRequest() {
      resolve(answer.trim() || "missing");
    },
  });
  try {
    binary.writeByteArray(Array.from(bytes));
  } catch (error) {
    console.error(error);
    resolve("missing");
  }
  return promise;
}

function tell(answer) {
  const message = {
    busy: "Another file is already waiting for your answer in the Purili download window.",
    refused:
      "Purili can only open files that are in its downloads folder. This file wasn’t opened.",
  }[answer];
  Services.prompt.alert(
    Services.wm.getMostRecentWindow("navigator:browser"),
    "Purili download",
    message ??
      "The Purili download helper isn’t running, so this file wasn’t opened. Restart Purili and try again."
  );
}

/* The path below the downloads folder, or null when it is somewhere else. */
function below(folder, path) {
  const start = folder.endsWith("/") ? folder : folder + "/";
  return path.startsWith(start) ? path.slice(start.length) : null;
}

async function send(action, path) {
  try {
    // The launcher always mounts the downloads folder here.
    const folder = PathUtils.join(Services.env.get("HOME"), "Downloads");
    let request = { action, place: "downloads", path: below(folder, path) };
    if (request.path === null && action === "open") {
      // "Open" without saving puts the file in the browser's own temporary
      // folder, which can't be seen from outside. The helper deletes this copy.
      const temp = PathUtils.join(folder, TEMP_FOLDER);
      await IOUtils.makeDirectory(temp, { permissions: 0o700 });
      const name = PathUtils.filename(path);
      await IOUtils.copy(path, PathUtils.join(temp, name));
      request = { action, place: "temp", path: name };
    }
    const answer = request.path === null ? "refused" : await ask(request);
    if (request.place === "temp" && answer !== "ok") {
      await IOUtils.remove(PathUtils.join(folder, TEMP_FOLDER, request.path), {
        ignoreAbsent: true,
      });
    }
    if (answer !== "ok") {
      tell(answer);
    }
  } catch (error) {
    // Never fall back to the browser's own way of opening files.
    console.error(error);
    tell("missing");
  }
}

let installed = false;

export const PuriliDownloads = {
  init() {
    // The window without Tor is an ordinary browser and opens files itself.
    if (installed || Services.env.get("PURILI_MODE") === "without-tor") {
      return;
    }
    installed = true;
    // Every way of opening a download, in the panel, the library window and
    // about:downloads, ends in one of these four functions. Files that Purili
    // can show in a tab, such as PDFs, never reach them.
    lazy.DownloadIntegration.launchFile = file => {
      send("open", file.path);
    };
    lazy.DownloadIntegration.showContainingDirectory = async path => {
      send("show", path);
    };
    lazy.DownloadsCommon.showDownloadedFile = file => {
      send("show", file.path);
    };
    lazy.DownloadsCommon.showDirectory = () => {
      tell("refused");
    };
  },
};
