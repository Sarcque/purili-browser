# Network wall and launcher

`purili-wall` starts Tor, then runs the browser in a closed-off network whose only way out is Tor.

    your computer:   purili-wall  ->  tor  ->  internet
                          |            ^
    behind the wall:   browser  -------+   (Unix sockets only)

The browser has no network connection, no route and no name server. If the wall can't be set up, or doesn't
pass its checks, the browser is never started, Tor isn't started either, and a message says why. There is no
"continue anyway".

## How it works

- **bubblewrap** creates the browser's own network, file, process and user namespaces. This is the kernel
  technique of the Tor Project's oniux, but without its virtual network card: Tor Browser can speak to Tor over a
  Unix socket, so the browser needs no network at all.
- **The check runs inside the wall** and then starts the browser there, so what was checked is what is used.
- **Files:** the browser sees system programs (read-only), its own files (read-only), its profile, and one
  downloads folder. `/run`, the real `/tmp`, D-Bus and other apps' files are absent. This also protects the
  network wall, because services such as systemd's name lookup answer over Unix sockets from inside any network.
- **Tor's control socket is filtered** (`controlfilter.go`). Unfiltered, a hacked browser could simply ask Tor for
  the real IP address, or tell it to connect elsewhere. New identity and route information pass.
- **A system call filter** blocks socket types that ignore network namespaces, io_uring and 32-bit calls.
- **X11 go-between** (`xauth.go`): see Known gaps.
- **A restart by the browser itself** stays behind the same wall (`supervise` in `inside.go`).
- **When Tor stops**, the browser is closed.

## Build and run

Needs Go 1.22 to build (standard library only), and bubblewrap to run (on X11 also xauth). x86-64 and ARM64.

    CGO_ENABLED=0 go build -trimpath -o purili-wall .
    purili-wall --check                          # does the wall work here?
    purili-wall --tor-browser DIR [address]      # without --tor-browser: ~/.local/share/purili-browser/current
    purili-wall --exec -- COMMAND...             # any program behind the wall, for tests

Exit codes: 97 no wall, 98 Tor didn't connect, 99 Tor stopped, 2 wrong use. `--extra-torrc FILE` adds Tor
settings such as bridges. A `bwrap` beside `purili-wall` is used before the system's.

## Interface for the other parts

| Outside | Inside the wall |
| --- | --- |
| `~/Downloads/Purili Browser` (`--downloads`) | `/home/purili/Downloads`, writable |
| `versions/<version>/` through `current` | `/app/Browser`, read-only |
| `browser-data/` | `/app/Browser/TorBrowser/Data/Browser`, writable |
| `update/public/` | `/run/purili-update`, read-only |

The last three are in the data folder, `~/.local/share/purili-browser` (`--state`). `HOME` inside is `/home/purili`.

Helpers run outside the wall, after Tor connects, and get `PURILI_STATE_DIR`,
`PURILI_DOWNLOADS_DIR`, `PURILI_BROWSER` (Tor Browser's files) and `PURILI_HIDE` (folders that a browser without
Tor must not see, separated by ":"):

- `--handoff-helper PROGRAM` listens on `PURILI_HANDOFF_SOCKET` (open a site without Tor).
- `--downloads-helper PROGRAM` listens on `PURILI_DOWNLOADS_SOCKET`.
- `--update-helper PROGRAM` is run as `PROGRAM run --socks unix:PATH`, with a Tor route of its own.
- `--status-helper PROGRAM` starts first and shows how connecting goes. It reads one JSON object per line from
  standard input: `state` is `connecting` (with `percent` and `text`), `connected` or `failed` (with `title` and
  `detail`). Closing it while connecting cancels. If it ends with an error, connecting goes on without it.

In a complete build these programs are beside `purili-wall` and are used without any option (`useProgramsBeside`).

The sockets must exist within 5 seconds and must not be recreated. The browser gets only those sockets, under the
same variable names. A helper that doesn't start only costs its feature. Helpers get SIGTERM at the end. The
launcher holds a shared lock on `versions/<version>.lock` while the browser is open.

Each helper socket is a deliberate opening. A hacked browser can send anything to it, so every confirmation must
be shown outside the wall.

## Tests

    go test ./...
    sudo tests/refuse.sh ./purili-wall             # refuses when the wall is missing or broken
    sudo tests/run.sh ./purili-wall /tmp/work      # plays a hacked browser, on a private Tor network
    sudo tests/tor-dies.sh ./purili-wall /tmp/work
    sudo tests/real-browser.sh ./purili-wall /tmp/work TOR_BROWSER_DIR
    sudo tests/download.sh ./purili-wall /tmp/work PURILI_BUILD_DIR DOWNLOADS_SOURCE
    sudo tests/handoff.sh ./purili-wall /tmp/work TOR_BROWSER_DIR HANDOFF_SOURCE
    sudo tests/purili.sh ./purili-wall /tmp/work PURILI_BUILD_DIR CONNECT_WINDOW_SOURCE
    sudo tests/installed.sh /tmp/work PURILI_BUILD_DIR   # a complete build, started like an installed copy

`run.sh` first runs the same attempts without the wall, to show that they would succeed.

## Known gaps

- **User name:** the kernel's list of mounted folders shows real paths such as `/home/NAME/Downloads`. A web page
  can't read it, but a hacked browser can.
- **X11 desktops:** the browser gets a restricted key (`xauth.go`), so it can't type or click in other windows or
  take pictures of the screen. It can still read window titles and the clipboard. Wayland, used when available,
  should avoid this, but hasn't been tested yet. If the restricted key can't be made, the browser doesn't open.
- **No sound, camera, printing or graphics acceleration.** The usual sound service can open network connections
  itself, so it needs a safe go-between first.
- **Ubuntu 23.10 and later** need `packaging/apparmor-purili-browser` installed with administrator rights.
- **Not tested yet:** the real Tor network, a Wayland desktop, a system with AppArmor, ARM64, and bridges.
- The wall relies on the Linux kernel. A kernel flaw could break it.
