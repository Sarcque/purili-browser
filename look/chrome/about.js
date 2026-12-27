"use strict";

// Released builds come with Purili's own updater, in the folder above Browser.
{
  const file = Services.dirsvc.get("GreD", Ci.nsIFile).parent;
  file.append("programs");
  file.append("purili-update");
  if (file.exists()) {
    document.l10n.setAttributes(
      document.getElementById("policyDisabled"),
      "purili-about-updates-released"
    );
  }
}
