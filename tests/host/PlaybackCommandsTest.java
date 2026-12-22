// SPDX-License-Identifier: GPL-3.0-or-later

package dev.idroid.panel;

public final class PlaybackCommandsTest {
    public static void main(String[] args) {
        check(PlaybackCommands.play() == PlaybackCommands.Transport.PLAY,
                "physical Play must send the explicit Play usage");
        check(PlaybackCommands.pause() == PlaybackCommands.Transport.PAUSE,
                "physical/system Pause must stay explicit and never toggle-resume");
        check(PlaybackCommands.toggle() == PlaybackCommands.Transport.PLAY_PAUSE,
                "generic headset and unknown-state actions must send Play/Pause");

        check(PlaybackCommands.displayedPlayPauseKey() == PlaybackCommands.HID_PLAY_PAUSE,
                "the stateless notification button must send generic Play/Pause");
        check(PlaybackCommands.keyUsage(PlaybackCommands.Transport.NONE) == 0,
                "suppressed transport decision must not send a HID key");

        // Android 13 can derive MediaSession callbacks from PlaybackState even without a
        // metadata/state reporter. System Play therefore uses the safe generic toggle, while
        // an explicit Pause remains Pause.
        check(PlaybackCommands.systemPlay() == PlaybackCommands.Transport.PLAY_PAUSE,
                "system Play without guest state must use generic toggle");
        check(PlaybackCommands.systemPause() == PlaybackCommands.Transport.PAUSE,
                "system Pause must remain explicit Pause");

        System.out.println("PlaybackCommandsTest: ok");
    }

    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }
}
