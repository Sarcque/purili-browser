purili-tools-button =
    .tooltiptext = Save from this page
    .aria-label = Save from this page
purili-tools-title = Save from this page
purili-tools-screenshot = Screenshot
purili-tools-visible = What you see
purili-tools-whole = Whole page
purili-tools-area = Pick an area
purili-tools-media = Images, video and sound
purili-tools-media-detail = Pick what to save, all at once
purili-tools-media-none = Open a website to save its images and video

purili-shot-working = Taking the screenshot…
purili-shot-title = Screenshot
purili-shot-save = Save
purili-shot-copy = Copy
purili-shot-back = Back
purili-shot-saved = Saved to your downloads
purili-shot-copied = Copied
purili-shot-failed = The screenshot didn’t work. Try again after the page has loaded.
purili-shot-cut = This page is too long for one picture, so the end is missing.

purili-media-title = Save images, video and sound
purili-media-looking = Looking through the page…
purili-media-empty = There’s nothing on this page to save. If it loads more as you scroll, scroll down first.
purili-media-image = Images ({ $count })
purili-media-video = Video ({ $count })
purili-media-audio = Sound ({ $count })
purili-media-linked = Linked files ({ $count })
purili-media-small = Small images ({ $count })
purili-media-all = Select all
purili-media-item =
    .aria-label = { $name }
purili-media-size = { $width } × { $height }
purili-media-full-size = Full size
purili-media-full-switch = Save the full-size image when a thumbnail links to one
purili-media-thumbnails =
    { $count ->
        [one] One full-size image wasn’t available, so its thumbnail was saved.
       *[other] { $count } full-size images weren’t available, so their thumbnails were saved.
    }
purili-media-streamed =
    { $count ->
        [one] One video or sound here is streamed in pieces, so it can’t be saved.
       *[other] { $count } videos or sounds here are streamed in pieces, so they can’t be saved.
    }
purili-media-nothing-new = Already loaded, so the website isn’t asked for anything.
purili-media-again-tor =
    { $count ->
        [one] One file has to be requested from the website, over the same Tor route as this page.
       *[other] { $count } files have to be requested from the website, over the same Tor route as this page.
    }
purili-media-again-off =
    { $count ->
        [one] One file has to be requested from the website, which sees your real IP address.
       *[other] { $count } files have to be requested from the website, which sees your real IP address.
    }
purili-media-save =
    { $count ->
        [0] Save
        [one] Save 1 file
       *[other] Save { $count } files
    }
purili-media-cancel = Cancel
purili-media-stop = Stop
purili-media-progress = Saving { $done } of { $total }
purili-media-megabytes = { $size } MB so far
purili-media-done =
    { $count ->
        [0] Nothing was saved
        [one] Saved 1 file
       *[other] Saved { $count } files
    }
purili-media-done-detail = Photos can hold hidden details, such as where they were taken. Open them from the downloads list to get a clean copy.
purili-media-failed =
    { $count ->
        [one] One file couldn’t be saved.
       *[other] { $count } files couldn’t be saved.
    }
purili-media-show = Show in folder
purili-media-close = Done
