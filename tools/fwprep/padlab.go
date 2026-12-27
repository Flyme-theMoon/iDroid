// SPDX-License-Identifier: GPL-3.0-or-later

package main

import (
	"fmt"
	"io"
	"os"
	"path/filepath"

	"github.com/blacktop/go-plist"
)

// The Mac display page experiment from tiann/iDroid #4850. Keep the prior
// value and our most recent choice in the same atomic write as the override.
// A root with no experiment should see no new preference, even on first boot.
func padLabSurfaces(root, mode string) error {
	const key = "CAEnableIOSurfaceCompression"
	const saved = "PadLabSurfaceOverride"
	if mode == "" {
		return nil
	}
	if mode != "original" && mode != "linear" && mode != "compressed" {
		return fmt.Errorf("unknown surface mode %q", mode)
	}
	path := filepath.Join(root, "Library/Preferences/com.apple.WindowServer.plist")
	prefs := make(map[string]any)
	file, err := os.Open(path)
	if err == nil {
		defer file.Close()
		data, err := io.ReadAll(file)
		if err != nil {
			return err
		}
		if _, err := plist.Unmarshal(data, &prefs); err != nil || prefs == nil {
			return fmt.Errorf("cannot decode WindowServer preferences")
		}
	} else if !os.IsNotExist(err) {
		return err
	}
	current, exists := prefs[key]
	original := "unset"
	if exists {
		value, ok := current.(bool)
		if !ok {
			return fmt.Errorf("unexpected type for %s", key)
		}
		original = fmt.Sprint(value)
	}
	state, active := prefs[saved]
	if active {
		record, ok := state.(map[string]any)
		if !ok {
			return fmt.Errorf("bad %s", saved)
		}
		previous, ok := record["original"].(string)
		applied, valid := record["applied"].(bool)
		if !ok || !valid || (previous != "unset" && previous != "true" && previous != "false") {
			return fmt.Errorf("invalid %s", saved)
		}
		// If another tool changed the setting, leave that change intact on reset.
		if current == applied {
			original = previous
		}
	}
	if mode == "original" {
		if !active {
			return nil
		}
		delete(prefs, saved)
		if original == "unset" {
			delete(prefs, key)
		} else {
			prefs[key] = original == "true"
		}
	} else {
		compressed := mode == "compressed"
		if current == compressed {
			return nil
		}
		prefs[saved] = map[string]any{"original": original, "applied": compressed}
		prefs[key] = compressed
	}
	data, err := plist.Marshal(prefs, plist.BinaryFormat)
	if err != nil {
		return err
	}
	if file != nil {
		info, err := file.Stat()
		if err != nil {
			return err
		}
		return writeFileAtomicWithXattrs(path, data, info.Mode().Perm(), readGuestMetaXattrs(int(file.Fd())))
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	return writeFileAtomic(path, data)
}
