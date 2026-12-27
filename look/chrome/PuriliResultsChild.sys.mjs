/**
 * Shows search results on puri.li/search at the Safest level, where the page's
 * own scripts don't run. Everything is added as plain text and links.
 */
export class PuriliResultsChild extends JSWindowActorChild {
  async handleEvent() {
    const { document, contentWindow } = this;
    if (document.location.pathname !== "/search" || contentWindow.top !== contentWindow) {
      return;
    }
    const params = new URLSearchParams(document.location.search);
    const answer = await this.sendQuery("PuriliResults", {
      query: params.get("q") ?? "",
      page: params.get("page"),
      exact: params.get("exact") === "1",
    });
    if (answer && this.contentWindow) {
      this.show(answer);
    }
  }

  el(tag, props = {}, ...children) {
    const element = this.document.createElement(tag);
    for (const [name, value] of Object.entries(props)) {
      element.setAttribute(name, value);
    }
    element.append(...children);
    return element;
  }

  link(text, query, extra = {}) {
    return this.el("a", { href: `/search?${new URLSearchParams({ q: query, ...extra })}` }, text);
  }

  show({ query, page, found, text }) {
    const { document } = this;
    const main = this.el("main");
    if (found?.correction) {
      const { type, original, corrected } = found.correction;
      main.append(
        type === "showing"
          ? this.el("p", {}, `${text.showing} `, this.el("b", {}, corrected), ". ", this.link(`${text.instead} ${original}`, original, { exact: "1" }))
          : this.el("p", {}, `${text.suggestion} `, this.link(corrected, corrected))
      );
    }
    if (query && !found) {
      main.append(this.el("p", { role: "alert" }, `${text.failed} `, this.link(text.retry, query, { page })));
    } else if (found && !found.results.length) {
      main.append(this.el("p", {}, text.none));
    }
    if (found?.results.length) {
      const list = this.el("ol");
      for (const { url, title, address, description } of found.results) {
        list.append(
          this.el(
            "li",
            {},
            this.el("a", { href: url, rel: "noreferrer" }, this.el("cite", {}, address), this.el("h2", {}, title)),
            this.el("p", {}, description)
          )
        );
      }
      main.append(list);
    }
    const nav = this.el("nav");
    const exact = found && new URLSearchParams(document.location.search).get("exact") === "1" ? { exact: "1" } : {};
    if (page > 1) {
      nav.append(this.link(text.previous, query, { ...exact, page: page - 1 }));
    }
    if (found?.hasNext) {
      nav.append(this.link(text.next, query, { ...exact, page: page + 1 }));
    }
    main.append(nav);

    const body = this.el(
      "body",
      {},
      this.el(
        "header",
        {},
        this.el("a", { href: "/", class: "logo" }, "Purili", this.el("span", {}, ".")),
        this.el(
          "form",
          { action: "/search", method: "get", role: "search" },
          this.el("input", { name: "q", type: "text", value: query, autocomplete: "off", "aria-label": text.search }),
          this.el("button", {}, text.search)
        )
      ),
      main,
      this.el("footer", {}, text.note)
    );
    const head = this.el(
      "head",
      {},
      this.el("meta", { charset: "utf-8" }),
      this.el("meta", { name: "referrer", content: "no-referrer" }),
      this.el("title", {}, query ? `${query} - Purili` : "Purili")
    );
    const { windowUtils } = this.contentWindow;
    windowUtils.loadSheetUsingURIString("chrome://purili/content/results.css", windowUtils.AUTHOR_SHEET);
    for (const { name } of [...document.documentElement.attributes]) {
      if (name !== "lang") {
        document.documentElement.removeAttribute(name);
      }
    }
    document.documentElement.replaceChildren(head, body);
  }
}
