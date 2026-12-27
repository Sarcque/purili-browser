import { NetUtil } from "resource://gre/modules/NetUtil.sys.mjs";
import { clearTimeout, setTimeout } from "resource://gre/modules/Timer.sys.mjs";
import { SecurityLevelPrefs } from "moz-src:///toolkit/components/securitylevel/SecurityLevel.sys.mjs";

const API = "https://puri.li/api/search";
const TIMEOUT_MS = 60_000; // Tor can be slow.
const MAX_BYTES = 1_000_000;

const l10n = new Localization(["browser/purili.ftl"]);

/**
 * Gets search results for the simple results page. Purili's own page needs
 * scripts, which the Safest level turns off.
 */
export class PuriliResultsParent extends JSWindowActorParent {
  async receiveMessage({ name, data }) {
    // Only the page that asks may choose the query, and only at Safest.
    const principal = this.manager.documentPrincipal;
    if (
      name !== "PuriliResults" ||
      SecurityLevelPrefs.securityLevel !== "safest" ||
      principal.originNoSuffix !== "https://puri.li"
    ) {
      return null;
    }
    const query = String(data.query).trim().slice(0, 2000);
    const page = Math.max(1, Math.min(1000, parseInt(data.page) || 1));
    let found = null;
    if (query) {
      try {
        const ask = () => this.search(query, page, data.exact === true, principal);
        // The API answers 503 when it is busy, and asks to try again.
        const answer = await ask().catch(async e => {
          if (e.status !== 503) {
            throw e;
          }
          await new Promise(resolve => setTimeout(resolve, 1500));
          return ask();
        });
        found = this.clean(answer);
      } catch (e) {
        console.error("Purili search failed", e);
      }
    }
    const ids = [
      "purili-results-search",
      "purili-results-none",
      "purili-results-failed",
      "purili-results-retry",
      "purili-results-showing",
      "purili-results-instead",
      "purili-results-suggestion",
      "purili-results-previous",
      "purili-results-next",
      "purili-results-note",
    ];
    const values = await l10n.formatValues(ids.map(id => ({ id, args: { query } })));
    const text = Object.fromEntries(ids.map((id, i) => [id.replace("purili-results-", ""), values[i]]));
    return { query, page, found, text };
  }

  didDestroy() {
    this.channel?.cancel(Cr.NS_BINDING_ABORTED);
  }

  /** Ask the API, over the same Tor route as the page and without cookies. */
  search(query, page, exact, principal) {
    const params = new URLSearchParams({ q: query, page });
    if (exact) {
      params.set("exact", "1");
    }
    const channel = NetUtil.newChannel({
      uri: `${API}?${params}`,
      loadUsingSystemPrincipal: true,
    }).QueryInterface(Ci.nsIHttpChannel);
    // Tor Browser picks the route from these, so they must be the page's own.
    channel.loadInfo.originAttributes = principal.originAttributes;
    channel.QueryInterface(Ci.nsIPrivateBrowsingChannel).setPrivate(true);
    channel.loadFlags |=
      Ci.nsIRequest.LOAD_ANONYMOUS | Ci.nsIRequest.INHIBIT_CACHING | Ci.nsIRequest.LOAD_BYPASS_CACHE;
    channel.redirectionLimit = 0;
    this.channel = channel;
    const timer = setTimeout(() => channel.cancel(Cr.NS_ERROR_NET_TIMEOUT), TIMEOUT_MS);
    return new Promise((resolve, reject) => {
      NetUtil.asyncFetch(channel, (stream, status) => {
        clearTimeout(timer);
        this.channel = null;
        try {
          if (!Components.isSuccessCode(status) || channel.responseStatus !== 200) {
            const code = Components.isSuccessCode(status) ? channel.responseStatus : status;
            throw Object.assign(new Error(`status ${code}`), { status: code });
          }
          const size = stream.available();
          if (size > MAX_BYTES) {
            throw new Error("the answer is too large");
          }
          resolve(JSON.parse(NetUtil.readInputStreamToString(stream, size, { charset: "UTF-8" })));
        } catch (e) {
          reject(e);
        }
      });
    });
  }

  /** Keep only what the page shows, as short plain text and web addresses. */
  clean(answer) {
    const string = (value, length) => (typeof value === "string" ? value.slice(0, length) : "");
    const results = [];
    for (const result of answer.results.slice(0, 50)) {
      const url = URL.parse(string(result?.url, 4000));
      if (url && ["https:", "http:"].includes(url.protocol)) {
        results.push({
          url: url.href,
          title: string(result.title, 300) || url.host,
          address: string(result.displayUrl, 300) || url.host,
          description: string(result.description, 600),
        });
      }
    }
    const { type, original, corrected } = answer.correction ?? {};
    return {
      results,
      hasNext: answer.hasNext === true,
      correction:
        ["showing", "suggestion"].includes(type) && string(corrected, 2000)
          ? { type, original: string(original, 2000), corrected: string(corrected, 2000) }
          : null,
    };
  }
}
