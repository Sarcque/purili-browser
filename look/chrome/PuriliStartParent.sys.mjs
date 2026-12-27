import { PuriliWindow } from "chrome://purili/content/PuriliWindow.sys.mjs";
import { SecurityLevelPrefs } from "moz-src:///toolkit/components/securitylevel/SecurityLevel.sys.mjs";

export class PuriliStartParent extends JSWindowActorParent {
  receiveMessage(message) {
    const ui = PuriliWindow.get(this.browsingContext.topChromeWindow);
    switch (message.name) {
      case "PuriliStartState":
        return [
          SecurityLevelPrefs.securityLevel === "safest" && "PuriliSearchFallback",
          ui?.torIsManaged && "PuriliTorIsManaged",
        ].filter(Boolean);
      case "PuriliSeeRoute":
        ui?.toggleRoute();
        break;
      case "PuriliOpenWithoutTor":
        ui?.openWithoutTor(null);
        break;
    }
    return undefined;
  }
}
