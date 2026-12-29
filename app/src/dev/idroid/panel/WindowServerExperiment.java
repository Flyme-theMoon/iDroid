// SPDX-License-Identifier: GPL-3.0-or-later

package dev.idroid.panel;

import android.content.Context;
import android.content.SharedPreferences;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;
import android.util.Log;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

/**
 * Optional macOS WindowServer IOSurface preference experiment. This is a guest
 * configuration, not a GPU Host switch: only a fresh guest boot may change it.
 * fwprep owns restoration and verifies the plist result; this class records the
 * last preparation result, never claims to measure the running WindowServer.
 */
final class WindowServerExperiment {
    private static final String TAG = "iDroid";
    private static final String ENABLED = "mac-windowserver-linear";
    private static final String CHOICE_ROOT = "mac-windowserver-choice-root";
    static final String RESULT = "mac-windowserver-experiment-result";
    private static final String RESULT_ROOT = "mac-windowserver-result-root";
    static final String STDOUT = "fwprep-padlab-ws.result";
    static final String STDERR = "fwprep-padlab-ws.log";
    private static final String PREFIX = "padlab-ws-v1 ";

    private WindowServerExperiment() { }

    private static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("panel", Context.MODE_PRIVATE);
    }

    /** Match the installed directory, not just "files/mac/root", which is reused on import. */
    static String rootIdentity(File root) {
        if (!new File(root, "sbin/launchd").exists()) return null;
        try {
            StructStat stat = Os.lstat(root.getPath());
            return OsConstants.S_ISDIR(stat.st_mode) ? stat.st_dev + ":" + stat.st_ino : null;
        } catch (ErrnoException e) {
            return null;
        }
    }

    static String installedRoot(Context c) {
        return rootIdentity(new File(Device.MAC.home(c), "root"));
    }

    static boolean enabled(Context c, String identity) {
        SharedPreferences p = prefs(c);
        return identity != null && identity.equals(p.getString(CHOICE_ROOT, null))
                && p.getBoolean(ENABLED, false);
    }

    static void setEnabled(Context c, String identity, boolean enabled) {
        if (identity != null && identity.equals(installedRoot(c)))
            prefs(c).edit().putString(CHOICE_ROOT, identity).putBoolean(ENABLED, enabled).apply();
    }

    /** A replacement root has not opted in or had its preferences verified. */
    static void forgetRoot(Context c) {
        prefs(c).edit().remove(CHOICE_ROOT).remove(ENABLED).remove(RESULT_ROOT).remove(RESULT).apply();
    }

    static String summary(Context c) {
        String identity = installedRoot(c);
        SharedPreferences p = prefs(c);
        String record = identity != null && identity.equals(p.getString(RESULT_ROOT, null))
                ? p.getString(RESULT, "") : "";
        if (record.isEmpty()) return c.getString(R.string.settings_mac_ws_unverified);
        boolean linear = record.startsWith("linear:");
        String value = record.substring(record.indexOf(':') + 1);
        int description;
        switch (value) {
            case "linear": description = R.string.settings_mac_ws_linear; break;
            case "already-linear": description = R.string.settings_mac_ws_already_linear; break;
            case "original": description = R.string.settings_mac_ws_original; break;
            case "restored": description = R.string.settings_mac_ws_restored; break;
            case "external": description = R.string.settings_mac_ws_external; break;
            case "preparing": description = R.string.settings_mac_ws_preparing; break;
            default: description = R.string.settings_mac_ws_failed; break;
        }
        String text = c.getString(description);
        if (linear != enabled(c, identity)) text += "\n" + c.getString(R.string.settings_mac_ws_pending);
        return text;
    }

    // Only accept the protocol's one canonical success line for the requested mode.
    // An older helper may succeed at something unrelated or print a usage message.
    static String verifiedResult(String line, boolean linear) {
        if (!line.startsWith(PREFIX)) return null;
        String result = line.substring(PREFIX.length());
        if (result.endsWith("\n")) result = result.substring(0, result.length() - 1);
        if (linear) {
            return result.equals("linear") || result.equals("already-linear") ? result : null;
        }
        return result.equals("original") || result.equals("restored") || result.equals("external")
                ? result : null;
    }

    /** Called after ordinary fwprep job/repair, before launchd, even when disabled (restore). */
    static void prepare(Context c, File root, String identity, boolean linear) {
        if (identity == null || !identity.equals(rootIdentity(root))) {
            Log.w(TAG, "WindowServer preference skipped: macOS root identity unavailable or changed");
            prefs(c).edit().remove(RESULT_ROOT).remove(RESULT).apply();
            return;
        }
        String mode = linear ? "linear" : "original";
        prefs(c).edit().putString(RESULT_ROOT, identity).putString(RESULT, mode + ":preparing").apply();
        String result = null;
        Process process = null;
        try {
            File helper = new File(c.getApplicationInfo().nativeLibraryDir, "libfwprep.so");
            File home = root.getParentFile();
            File stdout = new File(home, STDOUT);
            ProcessBuilder builder = new ProcessBuilder(Pin.wrap(helper.getPath(), "padlab-ws", "-root",
                    root.getPath(), "-mode", mode))
                    .redirectOutput(stdout)
                    .redirectError(new File(home, STDERR));
            // If this app dies during preparation, the helper must not race the next guest boot.
            builder.environment().put("FWPREP_PARENT", Integer.toString(android.os.Process.myPid()));
            process = builder.start();
            if (!BootWait.exited(process, 10)) {
                Log.w(TAG, "WindowServer preference preparation timed out");
            } else if (process.exitValue() != 0) {
                Log.w(TAG, "WindowServer preference preparation failed (see " + STDERR + ")");
            } else if (stdout.isFile() && stdout.length() <= 128) {
                result = verifiedResult(new String(Files.readAllBytes(stdout.toPath()),
                        StandardCharsets.US_ASCII), linear);
            }
        } catch (IOException | RuntimeException e) {
            Log.w(TAG, "Cannot prepare the WindowServer preference", e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } finally {
            if (process != null && process.isAlive()) {
                // Do not start the guest while a timed-out helper might still edit its plist.
                process.destroyForcibly();
                boolean interrupted = false;
                for (;;) {
                    try {
                        process.waitFor();
                        break;
                    } catch (InterruptedException e) {
                        interrupted = true;
                    }
                }
                if (interrupted) Thread.currentThread().interrupt();
            }
        }
        if (result == null) {
            result = "failed";
            Log.w(TAG, "WindowServer preference is unverified; do not compare this run");
        }
        prefs(c).edit().putString(RESULT_ROOT, identity).putString(RESULT, mode + ":" + result).apply();
        Log.i(TAG, "padlab-ws requested=" + mode + " preparation=" + result);
    }
}
