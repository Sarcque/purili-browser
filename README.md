<p align="center"><img src="look/brand/logo.svg" width="88" alt="Purili logo"></p>
<h1 align="center">Purili Browser</h1>
<p align="center">A calm, modern privacy browser for Linux, built on Tor Browser.</p>

![The Purili start page](look/screenshots/start.png)

> [!WARNING]
> **This is an early test version. Don't rely on it for your safety.** Nobody outside the project has reviewed it, and it hasn't been tested on the real Tor network. It isn't ready to be passed on to other people until it has been tested on the real Tor network, on a normal Linux desktop, and with the extra approval step that recent Ubuntu versions need. If you are at risk, use [Tor Browser](https://www.torproject.org/download/).

## What it does

**Sends everything through Tor.** The browser runs behind a network wall whose only way out is Tor. If the wall can't be set up, the browser doesn't open.

![The Connect window, with a route of three relays](look/screenshots/connecting.png)

**Shows your route, and lets you start fresh.** One button closes your tabs, erases cookies and history, and picks a new route.

| Your route | Start fresh |
| --- | --- |
| ![Route panel](look/screenshots/route.png) | ![Start fresh dialog](look/screenshots/start-fresh.png) |

**Asks how careful to be.** At first start you choose one of Tor Browser's own security levels, explained in plain words.

![Security level question](look/screenshots/security-level.png)

**Searches with [Purili](https://puri.li).** At the Safest level, where scripts are off, results appear on a simple page that needs none.

![Search results at the Safest level](look/screenshots/search-safest.png)

**Opens sites without Tor in a separate orange window.** Use it for sites that block Tor. **Those sites see your real IP address.** Purili asks first, and the window can't see your Tor window's profile.

![The orange window without Tor](look/screenshots/without-tor.png)

**Blocks ads with uBlock Origin.** It is off by default in Tor windows, because websites can notice it. One switch turns it on.

![Ad block panel](look/screenshots/ad-block.png)

**Also built in:** screenshots, saving a page's images and video in one go, and a warning before a download opens in another app, with the option to remove hidden details such as photo location.

*The screenshots come from the real build with a pretend Tor connection. The article in the orange window is a made-up page.*

## What has been tested

On one Ubuntu 24.04 computer, x86-64, with Tor Browser 16.0.4:

- A simulated hacked browser tried to get past the network wall, on a private test Tor network. No attempt to reach the internet outside Tor succeeded.
- Our tests found no difference between what websites see in Purili and in Tor Browser, in 20 situations with ad blocking off. That doesn't prove that none exists.
- A complete build connects, opens and downloads through the test network, with its helper programs running.
- Two builds from the same input were identical.

## Not finished or not tested

- The real Tor network, and networks that block Tor. There is no setting for bridges in the Connect window yet.
- Wayland, ARM64, and computers with AppArmor. Ubuntu 23.10 and later need an extra AppArmor profile, which is untested.
- Sound, camera, printing and graphics acceleration don't work behind the wall.
- A hacked browser can still learn your computer's user name and, on X11, read window titles and the clipboard.
- There is no installer and no download yet. **Automatic updates are switched off**, and have never run on GitHub. The live updater hasn't been tried together with the launcher.
- Purili's own texts are in English only.

Each folder's README lists its other known gaps.

## Try it

For testing only. You need Linux on x86-64, Python 3 with Pillow, Go 1.27 and these Debian or Ubuntu packages:

    sudo apt install bubblewrap xauth python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-gtk-4.0

1. Download Tor Browser 16.0.4 for Linux and its signature from the [Tor Project](https://www.torproject.org/download/), and [check the signature](https://support.torproject.org/tbb/how-to-verify-signature). The build doesn't check it for you.
2. Build and start:

       PURILI_PROTOTYPE=1 updates/build/purili-build.sh tor-browser-linux-x86_64-16.0.4.tar.xz "$PWD/build"
       build/programs/purili-wall --tor-browser build

This copy never updates itself.

## How it fits together

| Folder | What |
| --- | --- |
| [`look`](look/README.md) | The design, and the script that turns Tor Browser into Purili |
| [`network-wall`](network-wall/README.md) | Starts Tor, and closes the browser off from everything else |
| [`tor-off-and-adblock`](tor-off-and-adblock/README.md) | The orange window and uBlock Origin |
| [`downloads`](downloads/README.md) | The download warning and cleaner |
| [`page-tools`](page-tools/README.md) | Screenshots and saving media |
| [`updates`](updates/README.md) | Signed updates, switched off for now |

For contributors: [TESTING.md](TESTING.md) lists what is tested and what is next, and [AGENTS.md](AGENTS.md) has the commands and rules.

## Licence

Purili's own code is under [GPL-3.0](LICENSE). Parts by others keep their licences; see [THIRD_PARTY.md](THIRD_PARTY.md).

Purili Browser is based on Tor Browser. It isn't made or endorsed by the Tor Project.
