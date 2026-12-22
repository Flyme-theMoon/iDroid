// SPDX-License-Identifier: GPL-3.0-or-later

package dev.idroid.panel;

/** Transport-command decisions for the generic Android media notification. */
final class PlaybackCommands {
    enum Transport { NONE, PLAY, PAUSE, PLAY_PAUSE, NEXT, PREVIOUS }

    // Consumer-page HID usages used by PanelLink's control records. Kept here so host tests
    // can verify the command selected by the generic MediaSession actions.
    static final int HID_PLAY = 0xB0;
    static final int HID_PAUSE = 0xB1;
    static final int HID_NEXT = 0xB5;
    static final int HID_PREVIOUS = 0xB6;
    static final int HID_PLAY_PAUSE = 0xCD;

    private PlaybackCommands() { }

    /** HID usage for a transport decision; 0 means no key should be sent. */
    static int keyUsage(Transport transport) {
        if (transport == null) return 0;
        switch (transport) {
            case PLAY: return HID_PLAY;
            case PAUSE: return HID_PAUSE;
            case PLAY_PAUSE: return HID_PLAY_PAUSE;
            case NEXT: return HID_NEXT;
            case PREVIOUS: return HID_PREVIOUS;
            default: return 0;
        }
    }

    /** The notification has no guest metadata/state, so its primary action is a generic toggle. */
    static int displayedPlayPauseKey() {
        return HID_PLAY_PAUSE;
    }

    /** An explicit physical Play key remains an explicit consumer Play usage. */
    static Transport play() {
        return Transport.PLAY;
    }

    /** An explicit Pause request must never be degraded into a toggle that can resume playback. */
    static Transport pause() {
        return Transport.PAUSE;
    }

    /**
     * Android 13 can derive the primary MediaSession button from PlaybackState even though this
     * slice has no guest state reporter. Use the generic consumer Play/Pause usage.
     */
    static Transport systemPlay() {
        return Transport.PLAY_PAUSE;
    }

    /** System PAUSE is explicit and must never restart an already-paused player. */
    static Transport systemPause() {
        return Transport.PAUSE;
    }

    /** A generic play/pause toggle for physical PLAY_PAUSE/headset keys. */
    static Transport toggle() {
        return Transport.PLAY_PAUSE;
    }
}
