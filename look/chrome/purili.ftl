# Purili Browser strings. Other languages fall back to this file.

purili-brand = { -brand-short-name }
purili-brand-without-tor = Without Tor

purili-start-search =
    .placeholder = Search, or ! for bangs
    .aria-label = Search Purili
# At the Safest level. Bangs need scripts on puri.li.
purili-start-search-simple =
    .placeholder = Search
    .aria-label = Search Purili
purili-start-search-button = Search
purili-start-tor-heading = Tor is on
purili-start-tor-body = Websites see a Tor address, not your real IP address.
purili-start-tor-link = See the route
purili-start-off-heading = Need a site that blocks Tor?
purili-start-off-body = Open it in a separate window that uses your real IP address.
purili-start-off-link = Open a window without Tor
purili-start-erased = History and cookies are erased when you close the browser.

purili-connect-heading = Keep your address to yourself
purili-connect-lede = Every site opens through the Tor network, so it doesn’t see your real IP address, unless you choose otherwise.
purili-connect-connecting = Connecting to Tor
purili-connect-auto =
    .label = Connect automatically next time
purili-connect-blocked = Tor is blocked where I am
purili-connect-you = You
purili-connect-you-detail = Only the first relay sees your address
purili-connect-first = First relay
purili-connect-first-detail = Knows you, not the website
purili-connect-second = Second relay
purili-connect-second-detail = Knows neither
purili-connect-third = Third relay
purili-connect-third-detail = Knows the site, not you
purili-connect-website = Website
purili-connect-website-detail = Sees the third relay

purili-tor-on =
    .label = Tor on
    .tooltiptext = See the route to this website
purili-tor-connecting =
    .label = Connecting
    .tooltiptext = Connecting to Tor
purili-tor-not-connected =
    .label = Not connected
    .tooltiptext = Nothing loads until you connect to Tor
# Tor is run by something other than this browser, which can't check it.
purili-tor-external =
    .label = Tor
    .tooltiptext = Tor is managed outside this browser
purili-tor-off =
    .label = Tor off
    .tooltiptext = Sites see your real IP
purili-fresh =
    .label = Start fresh
    .tooltiptext = Close everything and start a new session

purili-route-title = Route to this website
purili-route-title-none = Your route through Tor
purili-route-you = You
purili-route-you-detail = Address hidden from the website
purili-route-first = First relay
purili-route-middle = Second relay
purili-route-last = Third relay, the one the site sees
purili-route-onion-relay = Relay { $number }
purili-route-bridge = Bridge
purili-route-bridge-detail = Hides that you use Tor
purili-route-unknown = Unknown country
purili-route-onion = Onion site relays
purili-route-onion-detail = Chosen by the website
purili-route-website = Website
purili-route-encrypted = Encrypted connection
purili-route-unencrypted = Not encrypted
purili-route-none-detail = Open a website to see the relays it uses
purili-route-new = Use a new route for this site
purili-route-without-tor = Open this site without Tor…

purili-fresh-title = Start fresh?
purili-fresh-body = This makes it much harder for websites to link what you do next to what you did before.
purili-fresh-tabs =
    { $count ->
        [one] Closes your tab
       *[other] Closes your { $count } tabs
    }
purili-fresh-erase = Erases cookies and history
purili-fresh-route = Picks a new route through Tor
purili-fresh-downloads = Keeps files you downloaded
purili-fresh-accept = Start fresh
purili-cancel = Cancel

purili-level-title = How careful should Purili be?
purili-level-body = Stricter levels turn off website features that attackers use. Some sites then stop working properly.
purili-level-standard = Standard
purili-level-standard-detail = Everything on websites works.
purili-level-safer = Safer
purili-level-safer-detail = Scripts are off on sites without a secure connection, so those may break. You click to play video and sound. Some fonts and math symbols are missing.
purili-level-safest = Safest
purili-level-safest-detail = Scripts are off everywhere, so many sites, logins and videos won’t work. Some images and icons are missing. Purili search shows a simpler page.
purili-level-note = You can change this later with the shield in the toolbar.
purili-level-continue = Continue
purili-level-restart = Restart and continue

purili-unavailable-title = This isn’t available yet
purili-unavailable-body = This build of Purili Browser can’t open windows without Tor.
purili-ok = OK

purili-about = { -brand-short-name } is based on Tor Browser. It isn’t made or endorsed by the Tor Project.

# About window
purili-about-updates = This build does not update itself.
purili-about-updates-released = Purili updates itself through Tor. Updates are used the next time you start it.

# Simple search results at the Safest level
purili-results-search = Search
purili-results-none = No results for “{ $query }”.
purili-results-failed = Purili search didn’t answer.
purili-results-retry = Try again
# These two are followed by a search term.
purili-results-showing = Showing results for
purili-results-instead = Search instead for
purili-results-suggestion = Did you mean
purili-results-previous = Previous
purili-results-next = Next
purili-results-note = This is the simple version of Purili search, because scripts are off at the Safest level.
