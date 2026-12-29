//go:build linux

package main

import (
	"os/exec"
	"strconv"
	"strings"
	"syscall"
	"testing"
)

func TestOpenFileLimitIsInheritedByNativeChild(t *testing.T) {
	var limits syscall.Rlimit
	if e := syscall.Getrlimit(syscall.RLIMIT_NOFILE, &limits); e != nil {
		t.Fatal(e)
	}
	const want = 65536
	if limits.Max < want {
		t.Skip("host hard file limit too low for production resource test")
	}
	if e := raiseOpenFiles(want); e != nil {
		t.Fatal(e)
	}
	b, e := exec.Command("sh", "-c", "ulimit -Sn").Output()
	if e != nil {
		t.Fatal(e)
	}
	got, e := strconv.ParseUint(strings.TrimSpace(string(b)), 10, 64)
	if e != nil {
		t.Fatal(e)
	}
	if got < want {
		t.Fatalf("native child received %d open files, expected at least %d", got, want)
	}
}
