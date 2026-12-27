// purili-update keeps an installed Purili Browser up to date through Tor.
package main

import (
	"context"
	"flag"
	"fmt"
	"math/rand/v2"
	"os"
	"os/signal"
	"runtime"
	"syscall"
	"time"

	"purili/updates/internal/client"
	"purili/updates/trust"
)

// Set when building, with -ldflags "-X main.metadataURL=… -X main.filesURL=…".
var metadataURL, filesURL string

const (
	checkEvery = 6 * time.Hour
	retryFirst = 5 * time.Minute
)

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "purili-update:", err)
		os.Exit(1)
	}
}

func run() error {
	usage := fmt.Errorf("usage: purili-update run|check --socks unix:/path")
	if len(os.Args) < 2 {
		return usage
	}
	fs := flag.NewFlagSet(os.Args[1], flag.ExitOnError)
	socks := fs.String("socks", "", "Tor's SOCKS address: unix:/path or 127.0.0.1:port")
	home := fs.String("home", os.Getenv("PURILI_STATE_DIR"), "folder that holds versions/ and current")
	c := &client.Client{MetadataURL: metadataURL, FilesURL: filesURL, Root: trust.Root, Platform: "linux-" + map[string]string{"amd64": "x86_64", "arm64": "aarch64"}[runtime.GOARCH]}
	prototypeFlags(fs, c)
	fs.Parse(os.Args[2:])
	c.Socks, c.Home = *socks, *home
	if c.Home == "" {
		return fmt.Errorf("set --home or PURILI_STATE_DIR")
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	switch os.Args[1] {
	case "check":
		st, err := c.Check(ctx)
		fmt.Printf("%s installed=%s ready=%s\n", st.State, st.Installed, st.Ready)
		return err
	case "run":
		return loop(ctx, c)
	}
	return usage
}

// loop checks at start and then every few hours at an uneven interval, so the
// timing doesn't identify a user.
func loop(ctx context.Context, c *client.Client) error {
	if err := c.Prune(); err != nil {
		return err
	}
	retry := retryFirst
	for {
		st, err := c.Check(ctx)
		if ctx.Err() != nil {
			return nil
		}
		wait := checkEvery
		if err != nil {
			fmt.Fprintf(os.Stderr, "purili-update: %s: %v\n", st.State, err)
			wait = min(retry, checkEvery)
			retry *= 2
		} else {
			retry = retryFirst
		}
		select {
		case <-ctx.Done():
			return nil
		case <-time.After(wait/2 + rand.N(wait)):
		}
	}
}
