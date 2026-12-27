//go:build !prototype

package main

import (
	"flag"

	"purili/updates/internal/client"
)

func prototypeFlags(*flag.FlagSet, *client.Client) {}
