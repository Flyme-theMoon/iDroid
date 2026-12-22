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

        PanelLifecycle.panelStarted(oldPanel);
        PanelLifecycle.panelStarted(replacementPanel);

        check(!PanelLifecycle.retireAfterPanelStop(oldPanel, false),
                "stopping the old panel while a replacement is started must keep shared audio");
        check(PanelLifecycle.hasStartedPanel(),
                "the replacement panel remains registered after the old panel stops");

        check(PanelLifecycle.retireAfterPanelStop(replacementPanel, false),
                "the last started panel may retire shared audio when background audio is off");
        check(!PanelLifecycle.hasStartedPanel(), "all panels are removed after the final stop");

        // Background retention intentionally keeps the reader after HOME even with no panel.
        Object homePanel = new Object();
        PanelLifecycle.panelStarted(homePanel);
        check(!PanelLifecycle.retireAfterPanelStop(homePanel, true),
                "enabled background retention keeps audio after the last panel stops");
        check(!PanelLifecycle.hasStartedPanel(), "HOME still removes the stopped Activity registration");

        System.out.println("PanelLifecycleTest: ok");
    }
}
