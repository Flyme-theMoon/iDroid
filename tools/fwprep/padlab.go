// SPDX-License-Identifier: GPL-3.0-or-later

package main

import (
	"fmt"
	"os"
)

// The settings build stored its rollback record inside the plist. Remove it
// together with the override in one write, preserving unrelated preferences.
func wsRestoreLegacy(r *os.Root, d wsDoc) (string, error) {
	const key = "PadLabSurfaceOverride"
	record, _ := d.keys[key].(map[string]any)
	before, _ := record["original"].(string)
	applied, ok := record["applied"].(bool)
	if !ok || (before != "true" && before != "false" && before != "unset") {
		return "", fmt.Errorf("invalid %s", key)
	}
	if before == "unset" {
		before = "no-key"
	}
	result := "restored"
	if d.keys[wsKey] != applied {
		before = d.state()
		result = "external"
	}
	delete(d.keys, key)
	if err := wsWrite(r, d, before); err != nil {
		return "", err
	}
	check, err := readWS(r)
	if err != nil {
		return "", err
	}
	if _, exists := check.keys[key]; exists || check.state() != before {
		return "", fmt.Errorf("legacy restore readback mismatch")
	}
	return result, nil
}

// Set only by the PadLab build. Official builds keep the upstream default.
var padLabBuild string
