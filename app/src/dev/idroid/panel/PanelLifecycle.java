// SPDX-License-Identifier: GPL-3.0-or-later

package dev.idroid.panel;

import java.util.WeakHashMap;

/**
 * Started panel Activity registry used to distinguish replacement overlap from final stop.
 *
 * <p>The registry is intentionally Android-free so host JVM tests can exercise the exact
 * start/stop ordering without compiling {@code AudioLink}'s media framework dependencies.
 */
final class PanelLifecycle {
    private static final WeakHashMap<Object, Boolean> STARTED_PANELS = new WeakHashMap<>();

    private PanelLifecycle() { }

    static synchronized void panelStarted(Object panel) {
        if (panel != null) STARTED_PANELS.put(panel, Boolean.TRUE);
    }

    static synchronized void panelStopped(Object panel) {
        if (panel != null) STARTED_PANELS.remove(panel);
    }

    static synchronized boolean hasStartedPanel() {
        return !STARTED_PANELS.isEmpty();
    }

    /**
     * Removes a stopping panel and decides whether shared audio may be released. The registry
     * mutation and policy decision are atomic; the caller performs its own audio teardown after
     * this method returns.
     */
    static synchronized boolean retireAfterPanelStop(Object panel, boolean retainBackground) {
        panelStopped(panel);
        return BackgroundPlaybackPolicy.releaseSharedReaderAfterPanelStop(
                retainBackground, hasStartedPanel());
    }
}
