package main

import (
	"bytes"
	"testing"
)

func TestX11HelloReplacesTheirKey(t *testing.T) {
	in := []byte{'l', 0, 11, 0, 0, 0, 3, 0, 5, 0, 0, 0, 'a', 'b', 'c', 0, '1', '2', '3', '4', '5', 0, 0, 0, 'N', 'E', 'X', 'T'}
	r := bytes.NewReader(in)
	got, err := x11Hello(r, "MIT-1", "key!")
	want := []byte{'l', 0, 11, 0, 0, 0, 5, 0, 4, 0, 0, 0, 'M', 'I', 'T', '-', '1', 0, 0, 0, 'k', 'e', 'y', '!'}
	if err != nil || !bytes.Equal(got, want) || r.Len() != 4 {
		t.Errorf("got %q, %v, %d left", got, err, r.Len())
	}
	if _, err := x11Hello(bytes.NewReader([]byte("GET / HTTP/1.1\r\n")), "", ""); err == nil {
		t.Error("accepted something that is not X11")
	}
}

func TestFirstKey(t *testing.T) {
	b := []byte("\x01\x00\x00\x02vm\x00\x0278\x00\x03MIT\x00\x04abcd")
	if n, k := firstKey(b); n != "MIT" || k != "abcd" {
		t.Errorf("got %q %q", n, k)
	}
	for i := range b {
		firstKey(b[:i]) // must not crash
	}
}
