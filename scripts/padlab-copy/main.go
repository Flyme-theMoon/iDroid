// SPDX-License-Identifier: GPL-3.0-or-later
// One-shot, local transfer between two stopped, debuggable apps. No network,
// external storage or source writes. Only use a pipe between these two processes.
// Linux/arm64, with user.* extended attributes for ikernel's guest metadata.
package main

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/gob"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"syscall"
	"time"

	"golang.org/x/sys/unix"
)

const original = "/data/user/0/dev.idroid.panel"
const lab = "/data/user/0/dev.moon.padlab"
const staging = ".padlab-import"

var items = []string{
	"files/device", "shared_prefs/setup.xml", "shared_prefs/panel.xml", "shared_prefs/mac-desktop.xml",
	"files/mac/mac-panel", "files/mac/mac-guide-seen", "files/mac/device-identity.applied",
	"files/mac/serial.applied", "files/mac/aks.key", "files/mac/firmware", "files/mac/root",
}

type attr struct {
	Name  string
	Value []byte
}
type entry struct {
	Name, Link string
	Kind       byte
	Mode       os.FileMode
	Mtime      int64
	Size       int64
	Attrs      []attr
}

var block = make([]byte, 256*1024)
var zero = make([]byte, len(block))
var names = make([]byte, 65536)
var count, total, links, attrs int64

func check(err error) {
	if err != nil {
		panic(err)
	}
}
func require(ok bool, msg string) {
	if !ok {
		panic(msg)
	}
}
func progress(e entry) {
	count++
	attrs += int64(len(e.Attrs))
	if e.Kind == 'h' {
		links++
	}
	total += e.Size
	if count%50000 == 0 || e.Kind == '!' {
		fmt.Fprintf(os.Stderr, "entries=%d bytes=%d hardlinks=%d attrs=%d\n", count, total, links, attrs)
	}
}

func metadata(path string) []attr {
	n, err := unix.Llistxattr(path, names)
	check(err)
	var out []attr
	for _, key := range strings.Split(string(names[:n]), "\x00") {
		if !strings.HasPrefix(key, "user.") {
			continue
		}
		n, err := unix.Lgetxattr(path, key, block[:65536])
		check(err)
		out = append(out, attr{key, bytes.Clone(block[:n])})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out
}

// Walk in lexical order so a second traversal in the destination can verify
// the same byte stream independent of Android UID, inode numbers and atime.
func send(w io.Writer) {
	enc := gob.NewEncoder(w)
	seen := map[uint64]string{}
	var visit func(string)
	visit = func(path string) {
		info, err := os.Lstat(path)
		check(err)
		st := info.Sys().(*syscall.Stat_t)
		e := entry{Name: path, Mode: info.Mode() & (os.ModePerm | os.ModeSticky | os.ModeSetgid | os.ModeSetuid), Mtime: info.ModTime().UnixNano()}
		switch {
		case info.IsDir():
			check(enc.Encode(entry{Kind: 'd', Name: path}))
			children, err := os.ReadDir(path)
			check(err)
			for _, c := range children {
				visit(filepath.Join(path, c.Name()))
			}
			e.Kind = 'D'
			e.Attrs = metadata(path)
		case info.Mode().IsRegular():
			if first, ok := seen[st.Ino]; ok {
				e.Kind = 'h'
				e.Link = first
				break
			}
			if st.Nlink > 1 {
				seen[st.Ino] = path
			}
			e.Kind = 'f'
			e.Size = info.Size()
			e.Attrs = metadata(path)
		case info.Mode()&os.ModeSymlink != 0:
			e.Kind = 'l'
			e.Link, err = os.Readlink(path)
			check(err)
		case info.Mode()&os.ModeSocket != 0:
			return // Live sockets are recreated at boot.
		case info.Mode()&os.ModeNamedPipe != 0:
			e.Kind = 'p'
		default:
			panic("unsupported file type: " + path)
		}
		check(enc.Encode(e))
		if e.Kind == 'f' && e.Size > 0 {
			f, err := os.Open(path)
			check(err)
			n, err := io.CopyBuffer(w, io.LimitReader(f, e.Size), block)
			check(err)
			check(f.Close())
			require(n == e.Size, "source changed")
		}
		progress(e)
	}
	for _, path := range items {
		visit(path)
	}
	end := entry{Kind: '!'}
	check(enc.Encode(end))
	progress(end)
}

func restore(e entry) {
	if e.Kind != 'l' {

		for _, a := range e.Attrs {
			require(strings.HasPrefix(a.Name, "user."), "invalid attribute")
			if err := unix.Lsetxattr(e.Name, a.Name, a.Value, 0); err != nil {
				panic(fmt.Errorf("restore xattr on %s: %w", e.Name, err))
			}
		}
		// Writing user.* needs owner write access. Restore read-only modes last.
		check(os.Chmod(e.Name, e.Mode))
	}
	t := unix.NsecToTimespec(e.Mtime)
	check(unix.UtimesNanoAt(unix.AT_FDCWD, e.Name, []unix.Timespec{t, t}, unix.AT_SYMLINK_NOFOLLOW))
}

func receive(r *bufio.Reader) {
	check(os.Mkdir(staging, 0700))
	check(os.Chdir(staging))
	for _, d := range []string{"files", "files/mac", "shared_prefs"} {
		check(os.Mkdir(d, 0700))
	}
	dec := gob.NewDecoder(r)
	dirs := map[string]bool{"files": true, "files/mac": true, "shared_prefs": true}
	regular := map[string]bool{}
	for {
		var e entry
		check(dec.Decode(&e))
		if e.Kind == '!' {
			progress(e)
			return
		}
		require(filepath.IsLocal(e.Name) && filepath.Clean(e.Name) == e.Name && dirs[filepath.Dir(e.Name)], "unsafe path")
		switch e.Kind {
		case 'd':
			check(os.Mkdir(e.Name, 0700))
			dirs[e.Name] = true
			continue
		case 'D':
			require(dirs[e.Name], "invalid directory")
			delete(dirs, e.Name)
		case 'l':
			check(os.Symlink(e.Link, e.Name))
		case 'p':
			check(unix.Mkfifo(e.Name, 0600))
		case 'h':
			require(regular[e.Link], "invalid link target")
			check(os.Link(e.Link, e.Name))
			progress(e)
			continue
		case 'f':
			f, err := os.OpenFile(e.Name, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
			check(err)
			for left := e.Size; left > 0; {
				b := block[:min(int64(len(block)), left)]
				_, err := io.ReadFull(r, b)
				check(err)
				if len(b) >= 4096 && bytes.Equal(b, zero[:len(b)]) {
					_, err = f.Seek(int64(len(b)), io.SeekCurrent)
				} else {
					_, err = f.Write(b)
				}
				check(err)
				left -= int64(len(b))
			}
			check(f.Truncate(e.Size))
			check(f.Close())
			regular[e.Name] = true
		default:
			panic("invalid type")
		}
		restore(e)
		progress(e)
	}
}

func main() {
	cwd, err := os.Getwd()
	check(err)
	require(len(os.Args) == 2, "expected send, receive, or verify")
	h := sha256.New()
	switch os.Args[1] {
	case "send":
		require(cwd == original, "source mismatch")
		w := bufio.NewWriterSize(io.MultiWriter(os.Stdout, h), 1<<20)
		send(w)
		check(w.Flush())
	case "receive":
		require(cwd == lab, "destination mismatch")
		receive(bufio.NewReaderSize(io.TeeReader(os.Stdin, h), 1<<20))
	case "verify":
		require(cwd == lab, "verification mismatch")
		check(os.Chdir(staging))
		send(h)
	default:
		panic("unknown mode")
	}
	fmt.Fprintf(os.Stderr, "%s %x %s\n", os.Args[1], h.Sum(nil), time.Now().UTC().Format(time.RFC3339))
}
