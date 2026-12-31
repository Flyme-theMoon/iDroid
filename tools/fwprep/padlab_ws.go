// SPDX-License-Identifier: GPL-3.0-or-later

package main

import (
	"crypto/rand"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"path"

	"github.com/blacktop/go-plist"
	"golang.org/x/sys/unix"
)

// An optional cold-boot policy, not a new fwprep default. Do not call it from
// prepareMacOSData, repairMacOSData, or job: those must never silently opt in.
const wsPrefs = "Library/Preferences/com.apple.WindowServer.plist"
const wsKey = "CAEnableIOSurfaceCompression"
const wsOwner = "private/var/idroid/padlab-ws-v1.json"
const wsMaxSize = 4 << 20

type wsJournal struct {
	Version       int
	Before, Phase string
	Target        string
}
type wsDoc struct {
	keys   map[string]any
	format int
	mode   os.FileMode
	xattrs map[string][]byte
	absent bool
}

func (d wsDoc) state() string {
	if d.absent {
		return "no-file"
	}
	v, ok := d.keys[wsKey]
	if !ok {
		return "no-key"
	}
	if v == true {
		return "true"
	}
	return "false" // readWS rejects non-booleans
}

// All names are fixed and resolved below this specific guest root. Never
// follow a symlink in place of the preference or the ownership journal.
func wsRead(r *os.Root, name string, limit int64) ([]byte, os.FileMode, map[string][]byte, error) {
	before, err := r.Lstat(name)
	if err != nil {
		return nil, 0, nil, err
	}
	if !before.Mode().IsRegular() {
		return nil, 0, nil, fmt.Errorf("%s: not a regular file", name)
	}
	f, err := r.OpenFile(name, os.O_RDONLY|unix.O_NOFOLLOW|unix.O_NONBLOCK, 0)
	if err != nil {
		return nil, 0, nil, err
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		return nil, 0, nil, err
	}
	if !st.Mode().IsRegular() || !os.SameFile(st, before) || st.Size() > limit {
		return nil, 0, nil, fmt.Errorf("%s: not a bounded regular file", name)
	}
	b, err := io.ReadAll(io.LimitReader(f, limit+1))
	if int64(len(b)) > limit {
		return nil, 0, nil, fmt.Errorf("%s: too large", name)
	}
	return b, st.Mode().Perm(), readGuestMetaXattrs(int(f.Fd())), err
}

func readWS(r *os.Root) (wsDoc, error) {
	d := wsDoc{keys: map[string]any{}, mode: 0644, format: plist.BinaryFormat}
	b, mode, x, err := wsRead(r, wsPrefs, wsMaxSize)
	if errors.Is(err, os.ErrNotExist) {
		d.absent = true
		return d, nil
	}
	if err != nil {
		return d, err
	}
	// The similarly named lowercase plist contains the independent framebuffer
	// settings. A case-folded mount or hard link must not alias the two domains.
	if other, e := r.Stat("Library/Preferences/com.apple.windowserver.plist"); e == nil {
		this, e := r.Stat(wsPrefs)
		if e != nil {
			return d, e
		}
		if os.SameFile(this, other) {
			return d, fmt.Errorf("WindowServer and windowserver preference domains alias")
		}
	} else if !errors.Is(e, os.ErrNotExist) {
		return d, e
	}
	d.mode, d.xattrs = mode, x
	var obj any
	format, err := plist.Unmarshal(b, &obj)
	if err != nil {
		return d, fmt.Errorf("%s: %w", wsPrefs, err)
	}
	var ok bool
	d.keys, ok = obj.(map[string]any)
	if !ok || d.keys == nil {
		return d, fmt.Errorf("%s: not a dictionary", wsPrefs)
	}
	if v, ok := d.keys[wsKey]; ok {
		if _, ok = v.(bool); !ok {
			return d, fmt.Errorf("%s: not a boolean; left unchanged", wsKey)
		}
	}
	if format == plist.XMLFormat || format == plist.BinaryFormat {
		d.format = format
	} else {
		return d, fmt.Errorf("%s: unsupported plist format %d", wsPrefs, format)
	}
	return d, nil
}

func wsSyncDir(r *os.Root, dir string) error {
	f, err := r.Open(dir)
	if err != nil {
		return err
	}
	defer f.Close()
	return f.Sync()
}

// fsync file and parent directory on both sides of the write-ahead journal.
// A temp name in the *same* directory avoids partially published preferences.
func wsAtomic(r *os.Root, name string, data []byte, mode os.FileMode, attrs map[string][]byte) error {
	dir := path.Dir(name)
	if err := r.MkdirAll(dir, 0755); err != nil {
		return err
	}
	// The guest usually has these directories. Persist newly created parent
	// entries as well, notably the private ownership directory on older roots.
	for p := dir; p != "."; p = path.Dir(p) {
		if err := wsSyncDir(r, path.Dir(p)); err != nil {
			return err
		}
	}
	var nonce [12]byte
	if _, err := rand.Read(nonce[:]); err != nil {
		return err
	}
	tmp := fmt.Sprintf("%s.padlab-%x", name, nonce)
	f, err := r.OpenFile(tmp, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return err
	}
	defer r.Remove(tmp)
	err = f.Chmod(mode)
	if err == nil {
		for k, v := range attrs {
			if err = unix.Fsetxattr(int(f.Fd()), k, v, 0); err != nil {
				break
			}
		}
	}
	if err == nil {
		_, err = f.Write(data)
	}
	if err == nil {
		err = f.Sync()
	}
	closeErr := f.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	if err = r.Rename(tmp, name); err != nil {
		return err
	}
	return wsSyncDir(r, dir)
}

func wsRemove(r *os.Root, name string) error {
	if err := r.Remove(name); err != nil {
		return err
	}
	return wsSyncDir(r, path.Dir(name))
}

func wsWrite(r *os.Root, d wsDoc, target string) error {
	switch target {
	case "no-key", "no-file":
		delete(d.keys, wsKey)
		if target == "no-file" && len(d.keys) == 0 {
			if d.absent {
				return nil
			}
			return wsRemove(r, wsPrefs)
		}
	case "true", "false":
		d.keys[wsKey] = target == "true"
	default:
		return fmt.Errorf("invalid original state %q", target)
	}
	raw, err := plist.Marshal(d.keys, d.format)
	if err != nil {
		return err
	}
	return wsAtomic(r, wsPrefs, raw, d.mode, d.xattrs)
}

func wsMarker(r *os.Root) (*wsJournal, error) {
	b, _, _, err := wsRead(r, wsOwner, 2048)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var j wsJournal
	if err = json.Unmarshal(b, &j); err != nil {
		return nil, err
	}
	switch j.Before {
	case "no-key", "no-file", "true", "false":
	default:
		return nil, fmt.Errorf("invalid PadLab baseline")
	}
	switch j.Phase {
	case "applying", "active", "restoring":
	default:
		return nil, fmt.Errorf("invalid PadLab phase")
	}
	if j.Version == 1 {
		j.Target = "false" // 29 Dec journals only supported linear.
	} else if j.Version != 2 || j.Target != "true" {
		return nil, fmt.Errorf("unsupported PadLab journal version")
	}
	return &j, nil
}

func (j *wsJournal) save(r *os.Root, phase string) error {
	j.Phase = phase
	b, err := json.Marshal(j)
	if err != nil {
		return err
	}
	return wsAtomic(r, wsOwner, b, 0600, nil)
}

func wsAtBaseline(before, now string) bool {
	// Another preference can legitimately have appeared in our new file.
	return before == now || (before == "no-file" && now == "no-key")
}

// A switch between overrides restores the old baseline first. Both phases
// remain recoverable if the launcher stops between writes.
func wsTransition(r *os.Root, mode string) (string, error) {
	on := mode != "original"
	target := "false"
	if mode == "compressed" {
		target = "true"
	} else if on && mode != "linear" {
		return "", fmt.Errorf("invalid WindowServer mode")
	}
	j, err := wsMarker(r)
	if err != nil {
		return "", err
	}

	d, err := readWS(r)
	if err != nil {
		return "", err
	}
	if _, legacy := d.keys["PadLabSurfaceOverride"]; legacy {
		if j != nil {
			return "", fmt.Errorf("conflicting WindowServer ownership records")
		}
		result, err := wsRestoreLegacy(r, d)
		if err != nil || !on || result == "external" {
			return result, err
		}
		return wsTransition(r, mode)
	}
	if j == nil && !on {
		return "original", nil
	}
	state := d.state()
	if j == nil {
		j = &wsJournal{Version: 1, Before: state, Target: target}
		if target == "true" {
			j.Version = 2
		}
		if err = j.save(r, "applying"); err != nil {
			return "", err
		}
	}
	if !on || j.Target != target || j.Phase == "restoring" {
		if j.Phase != "restoring" {
			if err = j.save(r, "restoring"); err != nil {
				return "", err
			}
		}
		if state == j.Target && j.Before != j.Target {
			if err = wsWrite(r, d, j.Before); err != nil {
				return "", err
			}
			d, err = readWS(r)
			if err != nil {
				return "", err
			}
			if !wsAtBaseline(j.Before, d.state()) {
				return "", fmt.Errorf("WindowServer restore readback mismatch")
			}
		} else if !wsAtBaseline(j.Before, state) {
			// An outside edit wins. When an override was requested after a crash
			// during a restore, keep the journal until an explicit OFF.
			if on {
				return "", fmt.Errorf("external WindowServer change during restore")
			}
			if err = wsRemove(r, wsOwner); err != nil {
				return "", err
			}
			return "external", nil
		}
		if err = wsRemove(r, wsOwner); err != nil {
			return "", err
		}
		if on {
			return wsTransition(r, mode)
		}
		return "restored", nil
	}
	if state != target {
		if j.Phase != "applying" || state != j.Before {
			return "", fmt.Errorf("WindowServer key changed externally; refusing to overwrite")
		}
		if err = wsWrite(r, d, target); err != nil {
			return "", err
		}
		d, err = readWS(r)
		if err != nil {
			return "", err
		}
		if d.state() != target {
			return "", fmt.Errorf("WindowServer override readback mismatch")
		}
	}
	if j.Phase != "active" {
		if err = j.save(r, "active"); err != nil {
			return "", err
		}
	}
	if j.Before == target {
		return "already-" + mode, nil
	}
	return mode, nil
}

// Lock the instance directory, not a writable lockfile inside the guest. Closing
// this descriptor (including SIGKILL) releases the lock. The Android launcher
// bounds the helper lifetime and reaps it before it can start WindowServer.
func wsLock(r *os.Root) (*os.File, error) {
	f, err := r.Open(".")
	if err != nil {
		return nil, err
	}
	for {
		err = unix.Flock(int(f.Fd()), unix.LOCK_EX)
		if !errors.Is(err, unix.EINTR) {
			break
		}
	}
	if err != nil {
		f.Close()
		return nil, err
	}
	return f, nil
}

func padlabWSCmd(args []string) error {
	fl := flag.NewFlagSet("padlab-ws", flag.ContinueOnError)
	root := fl.String("root", "", "macOS guest root")
	mode := fl.String("mode", "", "linear, compressed or original")
	if err := fl.Parse(args); err != nil {
		return err
	}
	if *root == "" || fl.NArg() != 0 || (*mode != "linear" && *mode != "compressed" && *mode != "original") {
		return fmt.Errorf("expected padlab-ws -root DIR -mode linear|compressed|original")
	}
	// Pin.wrap may exec taskset, but the app is still our parent. A killed
	// app must not leave an orphan racing the next boot. Checking the expected
	// PID after installing PDEATHSIG also closes the fork-to-prctl gap.
	if os.Getenv("FWPREP_PARENT") != "" {
		if err := endWithParent(); err != nil {
			return err
		}
	}
	r, err := os.OpenRoot(*root)
	if err != nil {
		return err
	}
	defer r.Close()
	lock, err := wsLock(r)
	if err != nil {
		return err
	}
	defer lock.Close()
	info, _, _, err := wsRead(r, "System/Library/CoreServices/SystemVersion.plist", 1<<20)
	if err != nil {
		return err
	}
	var sv struct{ ProductName string }
	if _, err = plist.Unmarshal(info, &sv); err != nil || sv.ProductName != "macOS" {
		return fmt.Errorf("not a macOS guest")
	}
	status, err := wsTransition(r, *mode)
	if err == nil {
		fmt.Println("padlab-ws-v1", status)
	}
	return err
}
