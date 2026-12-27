// Package keys loads signing keys. A key is named in one of two ways:
//
//	file:/path/key.pem            an unencrypted private key file
//	cmd:/path/public.pem:COMMAND  a key this program never sees, such as one on
//	                              a hardware token. COMMAND reads the message on
//	                              standard input and writes a DER signature
//	                              (ECDSA P-256 with SHA-256) to standard output.
package keys

import (
	"bytes"
	"crypto"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/x509"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strings"

	"github.com/sigstore/sigstore/pkg/signature"
	"github.com/theupdateframework/go-tuf/v2/metadata"
)

type signer struct {
	pub  *ecdsa.PublicKey
	sign func(msg []byte) ([]byte, error)
}

func (s *signer) PublicKey(...signature.PublicKeyOption) (crypto.PublicKey, error) { return s.pub, nil }

func (s *signer) SignMessage(r io.Reader, _ ...signature.SignOption) ([]byte, error) {
	msg, err := io.ReadAll(r)
	if err != nil {
		return nil, err
	}
	sig, err := s.sign(msg)
	if err != nil {
		return nil, err
	}
	if sum := sha256.Sum256(msg); !ecdsa.VerifyASN1(s.pub, sum[:], sig) {
		return nil, errors.New("the signature doesn't match the public key")
	}
	return sig, nil
}

func Load(spec string) (signature.Signer, error) {
	kind, rest, _ := strings.Cut(spec, ":")
	switch kind {
	case "file":
		b, err := readPEM(rest, "PRIVATE KEY")
		if err != nil {
			return nil, err
		}
		k, err := x509.ParsePKCS8PrivateKey(b)
		if err != nil {
			return nil, err
		}
		priv, ok := k.(*ecdsa.PrivateKey)
		if !ok || priv.Curve != elliptic.P256() {
			return nil, fmt.Errorf("%s is not an ECDSA P-256 key", rest)
		}
		return &signer{&priv.PublicKey, func(msg []byte) ([]byte, error) {
			sum := sha256.Sum256(msg)
			return ecdsa.SignASN1(rand.Reader, priv, sum[:])
		}}, nil
	case "cmd":
		pubPath, command, ok := strings.Cut(rest, ":")
		if !ok || command == "" {
			return nil, errors.New("want cmd:/path/public.pem:COMMAND")
		}
		pub, err := LoadPublic(pubPath)
		if err != nil {
			return nil, err
		}
		return &signer{pub, func(msg []byte) ([]byte, error) {
			c := exec.Command("sh", "-c", command)
			c.Stdin, c.Stderr = bytes.NewReader(msg), os.Stderr
			return c.Output()
		}}, nil
	}
	return nil, fmt.Errorf("key %q must start with file: or cmd:", spec)
}

func LoadPublic(path string) (*ecdsa.PublicKey, error) {
	b, err := readPEM(path, "PUBLIC KEY")
	if err != nil {
		return nil, err
	}
	k, err := x509.ParsePKIXPublicKey(b)
	if err != nil {
		return nil, err
	}
	pub, ok := k.(*ecdsa.PublicKey)
	if !ok || pub.Curve != elliptic.P256() {
		return nil, fmt.Errorf("%s is not an ECDSA P-256 key", path)
	}
	return pub, nil
}

func TUFKey(pub crypto.PublicKey) (*metadata.Key, error) { return metadata.KeyFromPublicKey(pub) }

func readPEM(path, kind string) ([]byte, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	p, _ := pem.Decode(b)
	if p == nil || p.Type != kind {
		return nil, fmt.Errorf("%s has no PEM block %q", path, kind)
	}
	return p.Bytes, nil
}

// Generate writes a new key pair as path.pem and path.pub.pem.
func Generate(path string) error {
	k, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return err
	}
	priv, err := x509.MarshalPKCS8PrivateKey(k)
	if err != nil {
		return err
	}
	pub, err := x509.MarshalPKIXPublicKey(&k.PublicKey)
	if err != nil {
		return err
	}
	f, err := os.OpenFile(path+".pem", os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	if err := errors.Join(pem.Encode(f, &pem.Block{Type: "PRIVATE KEY", Bytes: priv}), f.Close()); err != nil {
		return err
	}
	return os.WriteFile(path+".pub.pem", pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: pub}), 0o644)
}
