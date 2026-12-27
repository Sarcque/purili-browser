package main

import (
	"fmt"
	"os"
	"os/exec"
	"strings"
)

const wallTitle = "Purili Browser can't protect you on this computer, so it won't open."

// refuse tells the person why the browser stays closed. There is deliberately
// no "continue anyway".
func refuse(o *options, title, detail string) {
	fmt.Fprintf(os.Stderr, "\n%s\n\n%s\n", title, detail)
	if o.status.failed(title, detail) || o.noDialog || (os.Getenv("DISPLAY") == "" && os.Getenv("WAYLAND_DISPLAY") == "") {
		return
	}
	text := title + "\n\n" + detail
	for _, c := range [][]string{
		{"zenity", "--error", "--no-markup", "--title=Purili Browser", "--width=460", "--text=" + text},
		{"kdialog", "--title", "Purili Browser", "--error", text},
		{"xmessage", "-center", text},
	} {
		if p, err := exec.LookPath(c[0]); err == nil {
			exec.Command(p, c[1:]...).Run()
			return
		}
	}
}

func explainWallFailure(o *options, technical string) string {
	read := func(p string) string {
		b, _ := os.ReadFile(p)
		return strings.TrimSpace(string(b))
	}
	why := "The system refused to give the browser its own closed-off network."
	switch {
	case o.bwrapPath == "" || strings.Contains(technical, "not installed"):
		why = "A needed part, bubblewrap, is missing. Install the package named “bubblewrap” and try again."
	case read("/proc/sys/kernel/apparmor_restrict_unprivileged_userns") == "1":
		why = "This system only lets approved apps set up a closed-off network, which is normal on recent Ubuntu versions. Installing Purili Browser's AppArmor profile approves it."
	case read("/proc/sys/kernel/unprivileged_userns_clone") == "0", read("/proc/sys/user/max_user_namespaces") == "0":
		why = "This system has switched off “user namespaces”, which the closed-off network needs. The person who manages this computer can switch them on."
	}
	return why + "\n\nNothing was sent over the internet.\n\nTechnical detail: " + technical
}
