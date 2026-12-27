# Parts by others

Purili's own code is under the GNU General Public License, version 3 (`LICENSE`). These parts keep their own licences.

| Part | Where | Licence |
| --- | --- | --- |
| Page elements adapted from Tor Browser's connection page | `look/chrome/connect.html` | Copyright The Tor Project, Inc., [Tor Browser's licence](https://gitlab.torproject.org/tpo/applications/tor-browser) |
| uBlock Origin 1.78.2, Mozilla's signed package, unchanged ([source](https://github.com/gorhill/uBlock)) | `tor-off-and-adblock/vendor/ublock-origin.xpi` | GPL-3.0; licence texts are in the package |
| mat2 0.15.0, changed by `downloads/vendor/purili.patch` | `downloads/vendor/libmat2` | LGPL-3.0-or-later, `downloads/vendor/LICENSE.mat2` |
| Hanken Grotesk font | `look/chrome`, `look/connect-window` | SIL Open Font License 1.1, `look/OFL.txt` |
| Tor Browser's public signing key | `updates/trust/torbrowser.gpg` | Public key, for checking downloads |

The build downloads nothing itself: it changes an official Tor Browser that you supply, which has its own licences.
The updater uses the Go libraries listed in `updates/go.mod`.

"Tor" is a trademark of The Tor Project, Inc. Purili Browser isn't made or endorsed by the Tor Project.
