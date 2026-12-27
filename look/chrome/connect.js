"use strict";

/* Rewords the first two stages of the page and lights up the drawing. Tor
 * Browser's aboutTorConnect.js still does all the work: it sets the text and
 * the state, and this script reacts to what it set. Every other stage (offline,
 * bridges, errors) keeps Tor Browser's own explanation. */
(() => {
  const $ = id => document.getElementById(id);
  const relays = [...document.querySelectorAll("#purili-route .relay")];

  function setText(element, l10nId) {
    if (element.dataset.l10nId !== l10nId) {
      document.l10n.setAttributes(element, l10nId);
    }
  }
  function release(element) {
    delete element.dataset.l10nId;
  }

  function update() {
    const stage = aboutTorConnect.shownStage;
    if (!stage || document.body.dataset.stage === stage) {
      return;
    }
    document.body.dataset.stage = stage;
    // Tor Browser has just written its text for the new stage.
    const own = stage === "Start" || stage === "Bootstrapping";
    if (own) {
      setText(
        $("tor-connect-heading"),
        stage === "Start"
          ? "purili-connect-heading"
          : "purili-connect-connecting"
      );
      setText($("connectLongContentText"), "purili-connect-lede");
      setText($("configureButton"), "purili-connect-blocked");
    } else {
      for (const id of ["tor-connect-heading", "connectLongContentText"]) {
        release($(id));
      }
    }
  }

  function progress() {
    const done = Number($("progressBar").getAttribute("aria-valuenow"));
    const shown = ["Bootstrapping", "Bootstrapped"].includes(
      aboutTorConnect.shownStage
    );
    relays.forEach((relay, i) =>
      relay.classList.toggle("done", shown && done >= [10, 50, 95][i])
    );
  }

  // updateStage() is the one place where the page changes stage.
  const updateStage = aboutTorConnect.updateStage;
  aboutTorConnect.updateStage = function (...args) {
    for (const id of ["tor-connect-heading", "connectLongContentText"]) {
      release($(id));
    }
    updateStage.apply(this, args);
    update();
    progress();
  };
  new MutationObserver(progress).observe($("progressBar"), {
    attributeFilter: ["aria-valuenow"],
  });
  const quickstart = $("quickstartToggle");
  new MutationObserver(() => {
    if (quickstart.dataset.l10nId !== "purili-connect-auto") {
      quickstart.dataset.l10nAttrs = "label";
      setText(quickstart, "purili-connect-auto");
    }
  }).observe(quickstart, { attributeFilter: ["label"] });
})();
