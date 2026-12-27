package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"syscall"
	"time"
)

// statusWindow is an optional program outside the wall that shows how
// connecting goes. It reads one JSON object per line from standard input.
type statusWindow struct {
	in     io.WriteCloser
	exited chan struct{} // any end
	cancel chan struct{} // the person closed it
}

type status struct {
	State   string `json:"state"` // connecting, connected or failed
	Percent int    `json:"percent,omitempty"`
	Text    string `json:"text,omitempty"`
	Title   string `json:"title,omitempty"`
	Detail  string `json:"detail,omitempty"`
}

func startStatusWindow(program string) *statusWindow {
	if program == "" {
		return nil
	}
	cmd := exec.Command(program)
	cmd.Stderr = os.Stderr
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	in, err := cmd.StdinPipe()
	if err == nil {
		err = cmd.Start()
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "purili-wall: the status window did not start:", err)
		return nil
	}
	w := &statusWindow{in, make(chan struct{}), make(chan struct{})}
	go func() {
		// A window that couldn't open, for example without GTK 4, exits with an
		// error. That isn't a person who cancelled, so connecting goes on.
		if err := cmd.Wait(); err == nil {
			close(w.cancel)
		} else {
			fmt.Fprintln(os.Stderr, "purili-wall: the status window failed:", err)
		}
		close(w.exited)
	}()
	return w
}

func (w *statusWindow) show(s status) bool {
	if w == nil {
		return false
	}
	line, _ := json.Marshal(s)
	_, err := w.in.Write(append(line, '\n'))
	return err == nil
}

// cancelled never fires when there is no window.
func (w *statusWindow) cancelled() <-chan struct{} {
	if w == nil {
		return nil
	}
	return w.cancel
}

// failed shows the message and waits until the person closes the window. A
// window that closes at once didn't show it, so the caller must.
func (w *statusWindow) failed(title, detail string) bool {
	start := time.Now()
	if !w.show(status{State: "failed", Title: title, Detail: detail}) {
		return false
	}
	w.in.Close()
	<-w.exited
	return time.Since(start) > 500*time.Millisecond
}
