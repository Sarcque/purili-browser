/* Draws a page into a picture. The browser draws it itself: the page doesn't
 * scroll or resize, gets no events, and isn't asked for anything. */

import {
  downloadsFolder,
  listDownload,
  siteName,
} from "chrome://purili/content/page-tools/PuriliSaver.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  BrowserUtils: "resource://gre/modules/BrowserUtils.sys.mjs",
  ScreenshotsUtils: "moz-src:///browser/components/screenshots/ScreenshotsUtils.sys.mjs",
});

const TILE = 1024;
const MAX_SIDE = 32766;
// Above this many pixels, a sharp picture would need too much memory.
const MAX_SHARP_PIXELS = 80_000_000;
const MAX_PIXELS = 400_000_000;

export async function capture(browser, which) {
  const global = browser.browsingContext.currentWindowGlobal;
  const size = await global.getActor("PuriliPageTools").sendQuery("Size");
  return draw(global, size[which]);
}

/** Returns { canvas, cut }: cut is true when the page was too long to fit. */
async function draw(global, area) {
  const left = Math.floor(area.left);
  const top = Math.floor(area.top);
  const fullWidth = Math.max(1, Math.round(area.width));
  const fullHeight = Math.max(1, Math.round(area.height));
  // Always twice the size, whatever the screen: a shared picture then doesn't
  // tell what kind of screen it was made on.
  const fits =
    fullWidth * 2 <= MAX_SIDE &&
    fullHeight * 2 <= MAX_SIDE &&
    fullWidth * fullHeight * 4 <= MAX_SHARP_PIXELS;
  const scale = fits ? 2 : 1;
  const width = Math.min(fullWidth, MAX_SIDE);
  const height = Math.min(fullHeight, MAX_SIDE, Math.floor(MAX_PIXELS / width));
  const canvas = new OffscreenCanvas(width * scale, height * scale);
  const context = canvas.getContext("2d");
  context.fillStyle = "#fff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  for (let y = 0; y < height; y += TILE) {
    for (let x = 0; x < width; x += TILE) {
      const tile = await global.drawSnapshot(
        new DOMRect(left + x, top + y, Math.min(TILE, width - x), Math.min(TILE, height - y)),
        scale,
        "rgb(255,255,255)"
      );
      context.drawImage(tile, x * scale, y * scale);
      tile.close();
    }
  }
  return { canvas, cut: width < fullWidth || height < fullHeight };
}

export async function saveScreenshot(blob, browser) {
  const site = siteName(browser.currentURI);
  // No date or time in the name: it would tell when, and in which time zone.
  const path = await IOUtils.createUniqueFile(
    await downloadsFolder(),
    site ? `Screenshot of ${site}.png` : "Screenshot.png",
    0o600
  );
  await IOUtils.write(path, new Uint8Array(await blob.arrayBuffer()));
  await listDownload(browser, path, browser.currentURI.specIgnoringRef);
  return path;
}

export async function copyScreenshot(blob) {
  lazy.BrowserUtils.copyImageToClipboard(await blob.arrayBuffer());
}

/** Firefox's own tool for choosing an area, saving the way that we do. */
export function chooseArea(win) {
  Services.obs.notifyObservers(win, "menuitem-screenshot", "ToolbarButton");
}

export function replaceFirefoxNames() {
  lazy.ScreenshotsUtils.downloadScreenshot = async (_title, url, browser) => {
    if (!url) {
      return false;
    }
    try {
      await saveScreenshot(await (await fetch(url)).blob(), browser);
      return true;
    } catch (error) {
      console.error(error);
      return false;
    }
  };
}
