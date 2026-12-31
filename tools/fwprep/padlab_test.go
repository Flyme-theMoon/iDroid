// SPDX-License-Identifier: GPL-3.0-or-later

package main

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"

	"github.com/blacktop/go-plist"
)

func padLabSurfaces(root, mode string) error {
	r, err := os.OpenRoot(root)
	if err != nil {
		return err
	}
	defer r.Close()
	_, err = wsTransition(r, mode)
	return err
}

func TestPadLabSurfaces(t *testing.T) {
	const key = "CAEnableIOSurfaceCompression"
	for _, initial := range []any{nil, true, false} {
		root := t.TempDir()
		path := filepath.Join(root, "Library/Preferences/com.apple.WindowServer.plist")
		apply := func(mode string) {
			t.Helper()
			if err := padLabSurfaces(root, mode); err != nil {
				t.Fatal(err)
			}
		}
		apply("original")
		if _, err := os.Stat(path); !os.IsNotExist(err) {
			t.Fatal("unexpected default file")
		}
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		prefs := map[string]any{"Other": "keep"}
		if initial != nil {
			prefs[key] = initial
		}
		save := func() {
			if err := writePlist(path, prefs); err != nil {
				t.Fatal(err)
			}
		}
		save()
		if err := os.Chmod(path, 0o640); err != nil {
			t.Fatal(err)
		}
		check := func(want any, restored bool) {
			t.Helper()
			info, err := os.Stat(path)
			if err != nil || info.Mode().Perm() != 0o640 {
				t.Fatal("mode changed", err)
			}
			b, err := os.ReadFile(path)
			if err != nil {
				t.Fatal(err)
			}
			prefs = nil
			if _, err := plist.Unmarshal(b, &prefs); err != nil {
				t.Fatal(err)
			}
			if prefs[key] != want || prefs["Other"] != "keep" || (restored && prefs["PadLabSurfaceOverride"] != nil) {
				t.Fatalf("initial %v, want %v, got %#v", initial, want, prefs)
			}
		}
		apply("linear")
		apply("linear")
		check(false, false)
		apply("compressed")
		check(true, false)
		apply("original")
		check(initial, true)
		apply("linear")
		check(false, false)
		prefs[key] = true
		save()
		apply("original")
		check(true, true)
		bad := []byte("corrupt")
		if err := os.WriteFile(path, bad, 0o644); err != nil {
			t.Fatal(err)
		}
		if err := padLabSurfaces(root, "linear"); err == nil {
			t.Fatal("accepted corrupt file")
		}
		if b, err := os.ReadFile(path); err != nil || !bytes.Equal(b, bad) {
			t.Fatal("changed corrupt file")
		}
	}
}

func TestPadLabFreshRoot(t *testing.T) {
	root := t.TempDir()
	path := filepath.Join(root, "Library/Preferences/com.apple.WindowServer.plist")
	if err := padLabSurfaces(root, "linear"); err != nil {
		t.Fatal(err)
	}
	if got := readMacPlist(t, path)["CAEnableIOSurfaceCompression"]; got != false {
		t.Fatalf("linear: %v", got)
	}
	if err := padLabSurfaces(root, "original"); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		t.Fatal("should remove temporary plist", err)
	}
}

func TestPadLabLegacyAndCompressed(t *testing.T) {
	_, r := wsFixture(t)
	seedWS(t, r, map[string]any{wsKey: false, "PadLabSurfaceOverride": map[string]any{"applied": false, "original": "unset"}}, plist.XMLFormat)
	for _, mode := range []string{"compressed", "compressed", "linear", "compressed", "original"} {
		got, err := wsTransition(r, mode)
		if err != nil || (mode == "original" && got != "restored") || (mode != "original" && got != mode) {
			t.Fatal(mode, got, err)
		}
	}
	d, err := readWS(r)
	if err != nil || d.state() != "no-key" || len(d.keys) != 0 {
		t.Fatal(d, err)
	}
	seedWS(t, r, map[string]any{wsKey: true}, plist.BinaryFormat)
	if got, err := wsTransition(r, "compressed"); got != "already-compressed" || err != nil {
		t.Fatal(got, err)
	}
}

func TestPadLabUpgradeRollback(t *testing.T) {
	_, r := wsFixture(t)
	seedWS(t, r, map[string]any{wsKey: false}, plist.BinaryFormat)
	// Already active in the standalone build, without a Target field.
	if err := wsAtomic(r, wsOwner, []byte(`{"Version":1,"Before":"no-key","Phase":"active"}`), 0600, nil); err != nil {
		t.Fatal(err)
	}
	if got, err := wsTransition(r, "compressed"); err != nil || got != "compressed" {
		t.Fatal(got, err)
	}
	wantWS(t, r, false, "restored")
	if d, err := readWS(r); err != nil || d.state() != "no-key" {
		t.Fatal(d, err)
	}
	seedWS(t, r, map[string]any{wsKey: true, "PadLabSurfaceOverride": map[string]any{"applied": false, "original": "unset"}}, plist.XMLFormat)
	wantWS(t, r, false, "external")
	if d, err := readWS(r); err != nil || d.state() != "true" || len(d.keys) != 1 {
		t.Fatal(d, err)
	}
}

func TestPadLabOriginalDoesNotOptIntoLinear(t *testing.T) {
	root := t.TempDir()
	prior := padLabBuild
	defer func() { padLabBuild = prior }()
	padLabBuild = "1"
	if err := ensureMacLinearWindowServerSurfaces(root); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(root, wsPrefs)); !os.IsNotExist(err) {
		t.Fatal("Original must not create a WindowServer override", err)
	}
	padLabBuild = ""
	if err := ensureMacLinearWindowServerSurfaces(root); err != nil {
		t.Fatal(err)
	}
	if readMacPlist(t, filepath.Join(root, wsPrefs))[wsKey] != false {
		t.Fatal("ordinary builds must retain the upstream default")
	}
}
