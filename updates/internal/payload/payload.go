// Package payload packs a built browser folder into the archive users download,
// and unpacks it. The same folder always gives the same bytes, so two machines
// can compare their builds before a release is signed.
package payload

import (
	"archive/tar"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/klauspost/compress/zstd"

	"purili/updates/internal/version"
)

// InfoFile sits at the top of every installed copy and says what it is.
const InfoFile = "purili-release.json"

const maxUnpacked = 4 << 30

type Info struct {
	Version  string `json:"version"`
	Platform string `json:"platform"`
}

func ReadInfo(dir string) (Info, version.Version, error) {
	var in Info
	b, err := os.ReadFile(filepath.Join(dir, InfoFile))
	if err != nil {
		return in, version.Version{}, err
	}
	if err := json.Unmarshal(b, &in); err != nil {
		return in, version.Version{}, err
	}
	v, err := version.Parse(in.Version)
	return in, v, err
}

func Pack(dir string, info Info, w io.Writer) error {
	if _, err := os.Lstat(filepath.Join(dir, InfoFile)); err == nil {
		return fmt.Errorf("%s already contains %s", dir, InfoFile)
	}
	// One worker, so that the output doesn't depend on the number of cores.
	zw, err := zstd.NewWriter(w, zstd.WithEncoderLevel(zstd.SpeedBetterCompression), zstd.WithEncoderConcurrency(1))
	if err != nil {
		return err
	}
	tw := tar.NewWriter(zw)
	b, err := json.Marshal(info)
	if err != nil {
		return err
	}
	b = append(b, '\n')
	if err := tw.WriteHeader(header(InfoFile, tar.TypeReg, 0o644, int64(len(b)))); err != nil {
		return err
	}
	if _, err := tw.Write(b); err != nil {
		return err
	}
	// WalkDir visits names in sorted order.
	err = filepath.WalkDir(dir, func(p string, d fs.DirEntry, err error) error {
		if err != nil || p == dir {
			return err
		}
		rel, err := filepath.Rel(dir, p)
		if err != nil {
			return err
		}
		fi, err := d.Info()
		if err != nil {
			return err
		}
		switch {
		case d.IsDir():
			return tw.WriteHeader(header(rel+"/", tar.TypeDir, 0o755, 0))
		case d.Type() == fs.ModeSymlink:
			to, err := os.Readlink(p)
			if err != nil {
				return err
			}
			if !safeLink(rel, to) {
				return fmt.Errorf("%s links outside the browser folder", rel)
			}
			h := header(rel, tar.TypeSymlink, 0o777, 0)
			h.Linkname = to
			return tw.WriteHeader(h)
		case d.Type().IsRegular():
			mode := int64(0o644)
			if fi.Mode()&0o100 != 0 {
				mode = 0o755
			}
			if err := tw.WriteHeader(header(rel, tar.TypeReg, mode, fi.Size())); err != nil {
				return err
			}
			f, err := os.Open(p)
			if err != nil {
				return err
			}
			defer f.Close()
			_, err = io.Copy(tw, f)
			return err
		}
		return fmt.Errorf("%s is not a file, folder or link", rel)
	})
	if err != nil {
		return err
	}
	if err := tw.Close(); err != nil {
		return err
	}
	return zw.Close()
}

func header(name string, kind byte, mode, size int64) *tar.Header {
	return &tar.Header{Name: name, Typeflag: kind, Mode: mode, Size: size, ModTime: time.Unix(0, 0), Format: tar.FormatPAX}
}

func safeLink(name, to string) bool {
	return !filepath.IsAbs(to) && filepath.IsLocal(filepath.Join(filepath.Dir(name), to))
}

// Unpack writes an archive into dir, which must be new. os.Root makes the
// kernel refuse any path that would leave dir.
func Unpack(r io.Reader, dir string) error {
	if err := os.Mkdir(dir, 0o755); err != nil {
		return err
	}
	root, err := os.OpenRoot(dir)
	if err != nil {
		return err
	}
	defer root.Close()
	zr, err := zstd.NewReader(r, zstd.WithDecoderMaxWindow(128<<20))
	if err != nil {
		return err
	}
	defer zr.Close()
	tr := tar.NewReader(io.LimitReader(zr, maxUnpacked))
	for {
		h, err := tr.Next()
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return err
		}
		name := strings.TrimSuffix(h.Name, "/")
		if !filepath.IsLocal(name) {
			return fmt.Errorf("unsafe path %q in archive", h.Name)
		}
		switch h.Typeflag {
		case tar.TypeDir:
			err = root.Mkdir(name, 0o755)
		case tar.TypeSymlink:
			if !safeLink(name, h.Linkname) {
				return fmt.Errorf("unsafe link %q in archive", h.Name)
			}
			err = root.Symlink(h.Linkname, name)
		case tar.TypeReg:
			err = writeFile(root, name, fs.FileMode(h.Mode&0o755), tr)
		default:
			err = fmt.Errorf("unexpected entry %q in archive", h.Name)
		}
		if err != nil {
			return err
		}
	}
}

func writeFile(root *os.Root, name string, mode fs.FileMode, r io.Reader) error {
	f, err := root.OpenFile(name, os.O_CREATE|os.O_EXCL|os.O_WRONLY, mode)
	if err != nil {
		return err
	}
	if _, err := io.Copy(f, r); err != nil {
		f.Close()
		return err
	}
	return f.Close()
}
