//go:build prototype

package main

import (
	"flag"
	"os"

	"purili/updates/internal/client"
)

// prototypeFlags lets test builds use throwaway keys and a test address.
func prototypeFlags(fs *flag.FlagSet, c *client.Client) {
	c.AllowThrowawayKeys = true
	fs.Func("url", "onion address of a test server", func(u string) error {
		c.MetadataURL, c.FilesURL = u+"/metadata", u+"/files"
		return nil
	})
	fs.Func("root", "root.json made with throwaway keys", func(p string) (err error) {
		c.Root, err = os.ReadFile(p)
		return err
	})
}
