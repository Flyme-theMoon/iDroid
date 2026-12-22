// SPDX-License-Identifier: GPL-3.0-or-later

package dev.idroid.panel;

/**
 * Covers overlapping Activity replacement: the new panel starts before the old panel stops,
 * and the old onStop must not retire the process-wide AudioLink owned by the replacement.
 */
public final class PanelLifecycleTest {
    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    public static void main(String[] args) {
        Object oldPanel = new Object();
        Object replacementPanel = new Object();

        AudioLink.panelStarted(oldPanel);
        AudioLink.panelStarted(replacementPanel);

        check(!AudioLink.retireAfterPanelStop(oldPanel, false),
                "stopping the old panel while a replacement is started must keep shared audio");
        check(AudioLink.hasStartedPanel(),
                "the replacement panel remains registered after the old panel stops");

        check(AudioLink.retireAfterPanelStop(replacementPanel, false),
                "the last started panel may retire shared audio when background audio is off");
        check(!AudioLink.hasStartedPanel(), "all panels are removed after the final stop");

        // Background retention intentionally keeps the reader after HOME even with no panel.
        Object homePanel = new Object();
        AudioLink.panelStarted(homePanel);
        check(!AudioLink.retireAfterPanelStop(homePanel, true),
                "enabled background retention keeps audio after the last panel stops");
        check(!AudioLink.hasStartedPanel(), "HOME still removes the stopped Activity registration");

        System.out.println("PanelLifecycleTest: ok");
    }
}
