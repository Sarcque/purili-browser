package payload

import (
	"archive/tar"
	"bytes"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/klauspost/compress/zstd"
)

func TestSameInputSameBytes(t *testing.T) {
	var got [2]bytes.Buffer
	for i := range got {
		d := t.TempDir()
		for _, n := range []string{"b", "a", "c"} {
			p := filepath.Join(d, n)
			os.WriteFile(p, []byte(n), 0o600+os.FileMode(i)*0o44)
			os.Chtimes(p, time.Now(), time.Unix(int64(i)*1e6, 0))
		}
		if err := Pack(d, Info{"16.0.4-1", "linux-x86_64"}, &got[i]); err != nil {
			t.Fatal(err)
		}
	}
	if !bytes.Equal(got[0].Bytes(), got[1].Bytes()) {
		t.Fatal("same content gave different archives")
	}
}

func TestUnpackRefusesEscapes(t *testing.T) {
	for name, entries := range map[string][]tar.Header{
		"parent path":   {{Name: "../evil", Typeflag: tar.TypeReg}},
		"absolute path": {{Name: "/tmp/evil", Typeflag: tar.TypeReg}},
		"absolute link": {{Name: "l", Typeflag: tar.TypeSymlink, Linkname: "/etc"}},
		"parent link":   {{Name: "l", Typeflag: tar.TypeSymlink, Linkname: "../.."}},
		"hard link":     {{Name: "l", Typeflag: tar.TypeLink, Linkname: "/etc/passwd"}},
		"device":        {{Name: "d", Typeflag: tar.TypeChar}},
	} {
		t.Run(name, func(t *testing.T) {
			var b bytes.Buffer
			z, _ := zstd.NewWriter(&b)
			w := tar.NewWriter(z)
			for _, h := range entries {
				h.Mode = 0o644
				if err := w.WriteHeader(&h); err != nil {
					t.Fatal(err)
				}
			}
			w.Close()
			z.Close()
			if err := Unpack(&b, filepath.Join(t.TempDir(), "out")); err == nil {
				t.Fatal("accepted")
			}
		})
	}
}
