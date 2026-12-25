// SPDX-License-Identifier: GPL-3.0-or-later
package main

import (
	"bufio"
	"bytes"
	"encoding/gob"
	"golang.org/x/sys/unix"
	"os"
	"testing"
)

func TestRoundTrip(t *testing.T) {
	t.Chdir(t.TempDir())
	old := items
	defer func() { items = old }()
	items = []string{"files/mac/root"}
	root := "files/mac/root"
	check(os.MkdirAll(root, 0700))
	file := root + "/file"
	data := append(bytes.Repeat([]byte{0}, len(block)), []byte("last page")...)
	check(os.WriteFile(file, data, 0750))
	check(unix.Setxattr(file, "user.idroid.test", []byte{0, 1, 255}, 0))
	check(os.Chmod(file, 0555))
	check(unix.Setxattr(root, "user.example", []byte("directory"), 0))
	check(os.Link(file, root+"/hardlink"))
	check(os.Symlink("file", root+"/symlink"))
	check(os.Symlink("/nonexistent", root+"/absolute"))
	check(unix.Mkfifo(root+"/fifo", 0600))
	var before, after bytes.Buffer
	send(&before)
	receive(bufio.NewReader(bytes.NewReader(before.Bytes())))
	send(&after)
	if !bytes.Equal(before.Bytes(), after.Bytes()) {
		t.Fatal("source and restored streams differ")
	}
	src, err := os.Stat("../" + file)
	check(err)
	dst, err := os.Stat(file)
	check(err)
	if os.SameFile(src, dst) {
		t.Fatal("copy shares an inode with the original")
	}
	link, err := os.Stat(root + "/hardlink")
	check(err)
	if !os.SameFile(dst, link) {
		t.Fatal("lost hard link")
	}
}

func TestRejectExistingStage(t *testing.T) {
	t.Chdir(t.TempDir())
	check(os.Mkdir(staging, 0700))
	mustReject(t, nil)
}

func TestRejectEscapes(t *testing.T) {
	for _, bad := range []entry{
		{Name: "../source", Kind: 'f'},
		{Name: "files/../outside", Kind: 'd'},
		{Name: "files/hardlink", Kind: 'h', Link: "../outside"},
		{Name: "files/bad/sub", Kind: 'f'},
	} {
		t.Run(bad.Name, func(t *testing.T) {
			t.Chdir(t.TempDir())
			var data bytes.Buffer
			encoder := gob.NewEncoder(&data)
			check(encoder.Encode(entry{Name: "files/bad", Kind: 'l', Link: "../.."}))
			check(encoder.Encode(bad))
			check(encoder.Encode(entry{Kind: '!'}))
			mustReject(t, data.Bytes())
		})
	}
}

func mustReject(t *testing.T, data []byte) {
	t.Helper()
	defer func() {
		if recover() == nil {
			t.Fatal("unexpectedly accepted transfer")
		}
	}()
	receive(bufio.NewReader(bytes.NewReader(data)))
}
