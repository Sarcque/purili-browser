/** Passes clicks on the start page to the browser window. */
export class PuriliStartChild extends JSWindowActorChild {
  async handleEvent(event) {
    if (event.type !== "DOMContentLoaded") {
      this.sendAsyncMessage(event.type);
      return;
    }
    for (const name of await this.sendQuery("PuriliStartState")) {
      const win = this.contentWindow;
      win?.dispatchEvent(new win.CustomEvent(name));
    }
  }
}
