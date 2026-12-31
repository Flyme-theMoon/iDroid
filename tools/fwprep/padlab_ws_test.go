// SPDX-License-Identifier: GPL-3.0-or-later

package main

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"

	"github.com/blacktop/go-plist"
	"golang.org/x/sys/unix"
)

func wsFixture(t *testing.T) (string, *os.Root) {
	t.Helper()
	dir := t.TempDir()
	r, err := os.OpenRoot(dir)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { r.Close() })
	return dir, r
}

func seedWS(t *testing.T, r *os.Root, prefs map[string]any, format int) {
	t.Helper()
	raw, err := plist.Marshal(prefs, format)
	if err != nil {
		t.Fatal(err)
	}
	if err = wsAtomic(r, wsPrefs, raw, 0600, nil); err != nil {
		t.Fatal(err)
	}
}

func wantWS(t *testing.T, r *os.Root, on bool, result string) {
	t.Helper()
	mode := "original"
	if on {
		mode = "linear"
	}
	got, err := wsTransition(r, mode)
	if err != nil || got != result {
		t.Fatalf("linear=%v: got %q err=%v, want %q", on, got, err, result)
	}
}

func TestPadLabWSBaselineRoundtrip(t *testing.T) {
	for _, before := range []string{"no-file", "no-key", "true", "false"} {
		t.Run(before, func(t *testing.T) {
			_, r := wsFixture(t)
			if before != "no-file" {
				prefs := map[string]any{"untouched": "kept"}
				if before != "no-key" {
					prefs[wsKey] = before == "true"
				}
				seedWS(t, r, prefs, plist.XMLFormat)
			}
			wantWS(t, r, false, "original")
			expected := "linear"
			if before == "false" {
				expected = "already-linear"
			}
			wantWS(t, r, true, expected)
			d, err := readWS(r)
			if err != nil || d.state() != "false" {
				t.Fatalf("%v, %v", d, err)
			}
			st, err := r.Stat(wsPrefs)
			if err != nil {
				t.Fatal(err)
			}
			wantWS(t, r, true, expected)
			st2, err := r.Stat(wsPrefs)
			if err != nil || !os.SameFile(st, st2) {
				t.Fatal("unchanged preference rewritten", err)
			}
			wantWS(t, r, false, "restored")
			wantWS(t, r, false, "original") // repeated off/repair must not put false back
			d, err = readWS(r)
			if err != nil || d.state() != before {
				t.Fatalf("after restore: %+v, %v", d, err)
			}
			if before != "no-file" && (d.format != plist.XMLFormat || d.mode != 0600 || d.keys["untouched"] != "kept") {
				t.Fatalf("lost unrelated content/format/mode: %+v", d)
			}
			if _, err = r.Lstat(wsOwner); !os.IsNotExist(err) {
				t.Fatal("stale owner", err)
			}
		})
	}
}

func TestPadLabWSExternalChangesAndRootIsolation(t *testing.T) {
	_, r := wsFixture(t)
	_, other := wsFixture(t)
	wantWS(t, r, true, "linear")
	wantWS(t, other, false, "original")
	// A second preference added to a newly created file is not deleted.
	seedWS(t, r, map[string]any{wsKey: false, "new-key": int64(42)}, plist.BinaryFormat)
	wantWS(t, r, false, "restored")
	d, err := readWS(r)
	if err != nil || d.state() != "no-key" || d.keys["new-key"] == nil {
		t.Fatal(d, err)
	}
	wantWS(t, r, true, "linear")
	seedWS(t, r, map[string]any{wsKey: true, "new-key": "changed"}, plist.BinaryFormat)
	if _, err = wsTransition(r, "linear"); err == nil {
		t.Fatal("overrode external change")
	}
	wantWS(t, r, false, "external")
	d, err = readWS(r)
	if err != nil || d.state() != "true" || d.keys["new-key"] != "changed" {
		t.Fatal(d, err)
	}
}

func TestPadLabWSInterruptedTransitions(t *testing.T) {
	for _, tc := range []struct {
		name, phase  string
		cur, desired bool
		want         string
	}{
		{"interrupted-before-write", "applying", true, true, "linear"},
		{"interrupted-after-write", "applying", false, true, "linear"},
		{"cancel-pending", "applying", true, false, "restored"},
		{"rollback-before-rename", "restoring", false, false, "restored"},
		{"rollback-before-cleanup", "restoring", true, false, "restored"},
		{"reenable-during-rollback", "restoring", false, true, "linear"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			_, r := wsFixture(t)
			seedWS(t, r, map[string]any{wsKey: tc.cur, "other": "keep"}, plist.BinaryFormat)
			j := &wsJournal{Version: 1, Before: "true"}
			if err := j.save(r, tc.phase); err != nil {
				t.Fatal(err)
			}
			wantWS(t, r, tc.desired, tc.want)
			d, err := readWS(r)
			if err != nil || d.keys[wsKey] == tc.desired || d.keys["other"] != "keep" {
				t.Fatal(d, err)
			}
		})
	}
}

func TestPadLabWSCorruptionIsNotOverwritten(t *testing.T) {
	for _, kind := range []string{"non-boolean", "damaged", "non-dict", "bad-journal", "symlink", "parent-escape"} {
		t.Run(kind, func(t *testing.T) {
			_, r := wsFixture(t)
			seedWS(t, r, map[string]any{wsKey: "unexpected"}, plist.XMLFormat)
			target := wsPrefs
			switch kind {
			case "damaged":
				if err := wsAtomic(r, wsPrefs, []byte("not a plist"), 0644, nil); err != nil {
					t.Fatal(err)
				}
			case "non-dict":
				raw, _ := plist.Marshal([]string{"a"}, plist.XMLFormat)
				if err := wsAtomic(r, wsPrefs, raw, 0644, nil); err != nil {
					t.Fatal(err)
				}
			case "bad-journal":
				target = wsOwner
				if err := wsAtomic(r, wsOwner, []byte("{}"), 0600, nil); err != nil {
					t.Fatal(err)
				}
			case "symlink", "parent-escape":
				outside := t.TempDir()
				dst := filepath.Join(outside, filepath.Base(wsPrefs))
				if err := os.WriteFile(dst, []byte("outside"), 0600); err != nil {
					t.Fatal(err)
				}
				if err := r.Remove(wsPrefs); err != nil {
					t.Fatal(err)
				}
				link, to := wsPrefs, dst
				if kind == "parent-escape" {
					link, to = filepath.Dir(wsPrefs), outside
					if err := r.Remove(link); err != nil {
						t.Fatal(err)
					}
				}
				if err := r.Symlink(to, link); err != nil {
					t.Fatal(err)
				}
				if _, err := wsTransition(r, "linear"); err == nil {
					t.Fatal("followed unsafe symlink")
				}
				if got, err := os.ReadFile(dst); err != nil || string(got) != "outside" {
					t.Fatal("external file changed", err)
				}
				return
			}
			before, err := r.ReadFile(target)
			if err != nil {
				t.Fatal(err)
			}
			if _, err = wsTransition(r, "linear"); err == nil {
				t.Fatal("accepted invalid state")
			}
			after, err := r.ReadFile(target)
			if err != nil || !bytes.Equal(before, after) {
				t.Fatal("rewrote invalid input", err)
			}
		})
	}
}

func TestPadLabWSGuestMetadata(t *testing.T) {
	dir, r := wsFixture(t)
	seedWS(t, r, map[string]any{wsKey: true}, plist.BinaryFormat)
	dst := filepath.Join(dir, wsPrefs)
	name := "user.idroid.mode"
	attr := []byte{0x24, 0x01}
	if err := unix.Setxattr(dst, name, attr, 0); err != nil {
		t.Skipf("no usable guest xattrs: %v", err)
	}
	for i, on := range []bool{true, false} {
		wantWS(t, r, on, []string{"linear", "restored"}[i])
		var out [16]byte
		n, err := unix.Getxattr(dst, name, out[:])
		if err != nil || !bytes.Equal(out[:n], attr) {
			t.Fatalf("lost xattr after linear=%v", on)
		}
	}
}

func TestPadLabWSCommandMacOnly(t *testing.T) {
	dir, r := wsFixture(t)
	cmd := func(mode string) error { return padlabWSCmd([]string{"-root", dir, "-mode", mode}) }
	product := "System/Library/CoreServices/SystemVersion.plist"
	writeProduct := func(name string) {
		raw, _ := plist.Marshal(map[string]any{"ProductName": name}, plist.XMLFormat)
		if err := wsAtomic(r, product, raw, 0644, nil); err != nil {
			t.Fatal(err)
		}
	}
	writeProduct("iPhone OS")
	if err := cmd("linear"); err == nil {
		t.Fatal("accepted non-Mac")
	}
	if _, err := r.Lstat(wsOwner); !os.IsNotExist(err) {
		t.Fatal("non-Mac modified")
	}
	writeProduct("macOS")
	if err := cmd("typo"); err == nil {
		t.Fatal("accepted invalid mode")
	}
	if err := cmd("linear"); err != nil {
		t.Fatal(err)
	}
	if err := cmd("original"); err != nil {
		t.Fatal(err)
	}
}

func TestPadLabWSSeparateFramebufferDomain(t *testing.T) {
	_, r := wsFixture(t)
	seedWS(t, r, map[string]any{"framebuffer": "keep"}, plist.XMLFormat)
	lower := "Library/Preferences/com.apple.windowserver.plist"
	if err := r.Link(wsPrefs, lower); err != nil {
		t.Fatalf("create test alias: %v", err)
	}
	if _, err := wsTransition(r, "linear"); err == nil {
		t.Fatal("modified aliased framebuffer domain")
	}
	before, err := r.ReadFile(lower)
	if err != nil {
		t.Fatal(err)
	}
	if err = r.Remove(wsPrefs); err != nil {
		t.Fatal(err)
	}
	wantWS(t, r, true, "linear")
	wantWS(t, r, false, "restored")
	after, err := r.ReadFile(lower)
	if err != nil || !bytes.Equal(before, after) {
		t.Fatalf("lowercase framebuffer changed: %v", err)
	}
}

func TestPadLabWSSerializesWritersPerRoot(t *testing.T) {
	_, r := wsFixture(t)
	_, other := wsFixture(t)
	first, err := wsLock(r)
	if err != nil {
		t.Fatal(err)
	}
	defer first.Close()
	// Use an independent open file description, like another helper process.
	probe, err := r.Open(".")
	if err != nil {
		t.Fatal(err)
	}
	defer probe.Close()
	if err = unix.Flock(int(probe.Fd()), unix.LOCK_EX|unix.LOCK_NB); err != unix.EWOULDBLOCK {
		t.Fatalf("second writer not excluded: %v", err)
	}
	unrelated, err := wsLock(other)
	if err != nil {
		t.Fatal(err)
	}
	unrelated.Close()
	if err = first.Close(); err != nil {
		t.Fatal(err)
	}
	second, err := wsLock(r)
	if err != nil {
		t.Fatal(err)
	}
	second.Close()
}
