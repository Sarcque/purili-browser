"use strict";

// The page talks to the browser only through events that PuriliStartChild
// listens for on this page.
function send(type) {
  dispatchEvent(new CustomEvent(type, { bubbles: true }));
}

addEventListener("DOMContentLoaded", () => {
  document.getElementById("see-route").onclick = () => send("PuriliSeeRoute");
  document.getElementById("open-without-tor").onclick = () =>
    send("PuriliOpenWithoutTor");
  document.getElementById("search-form").addEventListener("submit", event => {
    if (!document.getElementById("search-input").value.trim()) {
      event.preventDefault();
    }
  });
  document.getElementById("search-input").focus();
});

let managed = false;
addEventListener("PuriliTorIsManaged", () => {
  managed = true;
  document.getElementById("tor-check").hidden = true;
});

// Sent by Tor Browser's own AboutTorChild.
addEventListener("InitialData", ({ detail }) => {
  const { torConnectEnabled, messageData } = detail;
  // Tor is managed outside the browser, so the page can't vouch for it, unless
  // Purili's own launcher started it (see PuriliTorIsManaged).
  document.getElementById("tor-check").hidden = torConnectEnabled || managed;
  if (messageData?.updateVersion) {
    const updated = document.getElementById("updated");
    updated.querySelector("a").href = messageData.updateURL;
    document.l10n.setAttributes(updated, "tor-browser-home-message-updated", {
      version: messageData.updateVersion,
    });
    updated.hidden = false;
  }
});

// Purili search needs JavaScript, which the Safest level turns off.
addEventListener("PuriliSearchFallback", () => {
  document.getElementById("search-form").action =
    "https://html.duckduckgo.com/html";
  document.l10n.setAttributes(
    document.getElementById("search-input"),
    "purili-start-search-fallback"
  );
});
