// Package trust holds the public keys that are built into the programs.
package trust

import _ "embed"

// Root is the Purili root file. It is empty until the owner has made the real
// keys, and an updater built without it refuses to run.
//
//go:embed root.json
var Root []byte
