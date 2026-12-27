# Page tools

The "Save from this page" button in the toolbar: screenshots (what you see, the whole page, an area), and saving a
page's images, video and sound in one go. They replace the extensions that most people install for this.

## Parts

`browser/` is included by `look/build.py`.

| File | Job |
| --- | --- |
| `PuriliPageTools.sys.mjs` | The button, panel and dialog. |
| `PuriliPageToolsChild.sys.mjs` | Reads the page: what media it has, small previews, its size. |
| `PuriliSaver.sys.mjs` | Fetches, checks and saves the files. |
| `PuriliScreenshot.sys.mjs` | Draws and saves screenshots. "Pick an area" is Firefox's own tool. |

It needs `PuriliWindow.get(window)` with `el()` and `withoutTor`, and `#purili-actions`, all from `look`.

## What a website can notice

- **Opening the panel:** the page loses focus, as with any browser menu.
- **Screenshots, and looking for media:** nothing else. No events, no scrolling, no requests.
- **Saving:** files that the page loaded come from the browser's memory. The rest are requested over the page's own
  Tor route, with the same headers as the page's own requests. Only the `Priority` header can differ slightly.
  Asking for many files at once, or for linked files that a visitor would normally open one by one, can still stand
  out. The dialog says how many files have to be requested.

## Full size instead of thumbnails

When a picture links to an address that ends like an image file, or a gallery script names a bigger version (such as
`data-full`), that one is saved instead. If it turns out to be a web page or missing, the thumbnail is saved. A switch
in the dialog turns this off. Links are never tried to find out what they are: that could sign someone out, and the
site would notice. So a thumbnail that links to a web page with the big picture on it stays a thumbnail.

## Rules to keep

- The reading code must never add elements, send events or load anything in the page.
- Never trust a file's name or type. `endingFor()` looks at the first bytes, and anything that isn't an image, video or
  sound is thrown away.
- The browser's main process never decodes a website's picture. Previews arrive as plain pixels.
- Files go into the downloads list, so that opening them there shows the warning from `downloads`.
- No date or time in file names. Screenshots are twice the page's size on every screen, except for very long pages
  (then once) and picked areas (then the screen's own scale).
- Closing the dialog or "Start fresh" must stop every request.

## Limits

- Streamed video (sent in pieces, as on YouTube) can't be saved, and neither can copy-protected video.
- Pictures that a page loads only while scrolling aren't found until they are on the page.
- At most 1,000 files for each frame. Whole-page screenshots stop at 32,766 pixels.
- Files opened from the file manager skip the warning, as with all downloads.
- Tested in the Tor window, with a stand-in for the Tor network. Not yet tested behind the network wall, in the
  window without Tor, or on real websites.

## Test

    python3 tests/try_browser.py BUILT_PURILI_FOLDER [FOLDER_FOR_PICTURES]
