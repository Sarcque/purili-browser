package main

import (
	"bytes"
	"encoding/binary"
	"errors"
	"os"
	"path/filepath"
	goruntime "runtime"
	"syscall"
)

const afVsock = 40

// The network namespace is the wall. This small filter closes the ways around
// it: socket types that ignore network namespaces (such as AF_VSOCK, which
// reaches the host of a virtual machine), and io_uring, which can open sockets
// without the socket system call.
func seccompProgram(arch string) ([]byte, error) {
	const (
		ld, jeq, jge, ret = 0x20, 0x15, 0x35, 0x06
		allow             = 0x7fff0000
		eperm             = 0x00050000 | uint32(syscall.EPERM)
		enosys            = 0x00050000 | uint32(syscall.ENOSYS)
	)
	var audit, sysSocket uint32
	switch arch {
	case "amd64":
		audit, sysSocket = 0xc000003e, 41
	case "arm64":
		audit, sysSocket = 0xc00000b7, 198
	default:
		return nil, errors.New("this processor type is not supported yet")
	}
	type ins struct {
		code   uint16
		jt, jf uint8
		k      uint32
	}
	p := []ins{
		{ld, 0, 0, 4}, // processor type of the call
		{jeq, 1, 0, audit},
		{ret, 0, 0, enosys}, // 32-bit calls would skip the checks below
		{ld, 0, 0, 0},       // call number
		{jge, 0, 1, 0x40000000},
		{ret, 0, 0, enosys}, // same for the x32 calls
		{jeq, 0, 1, 425},    // io_uring_setup, same number on both processors
		{ret, 0, 0, enosys},
		{jeq, 1, 0, sysSocket},
		{ret, 0, 0, allow},
		{ld, 0, 0, 16}, // socket family
		{jeq, 4, 0, syscall.AF_UNIX},
		{jeq, 3, 0, syscall.AF_INET},
		{jeq, 2, 0, syscall.AF_INET6},
		{jeq, 1, 0, syscall.AF_NETLINK},
		{ret, 0, 0, eperm},
		{ret, 0, 0, allow},
	}
	var b bytes.Buffer
	for _, i := range p {
		binary.Write(&b, binary.LittleEndian, i)
	}
	return b.Bytes(), nil
}

func seccompFile(rt *runtime) (*os.File, error) {
	prog, err := seccompProgram(goruntime.GOARCH)
	if err != nil {
		return nil, err
	}
	p := filepath.Join(rt.private, "filter")
	if err := os.WriteFile(p, prog, 0o600); err != nil {
		return nil, err
	}
	return os.Open(p)
}
