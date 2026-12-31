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

    static boolean available(Context c, Device device) {
        return device == Device.MAC && "dev.moon.padlab".equals(c.getPackageName());
    }

    static String mode(Context c, String identity) {
        if (identity == null) return "original";
        SharedPreferences p = prefs(c);
        String owner = p.getString(CHOICE_ROOT, null);
        if (owner != null && !identity.equals(owner)) return "original";
        // An explicit standalone choice supersedes any stale three-mode value.
        if (owner != null && p.contains(ENABLED)) return p.getBoolean(ENABLED, false) ? "linear" : "original";
        SharedPreferences experiments = Gpu.experiments(c);
        if (experiments.contains(MacExperiments.SURFACES)) {
            // Bind a choice from the original three-mode settings build once.
            if (owner == null) p.edit().putString(CHOICE_ROOT, identity).apply();
            return MacExperiments.surfaces(experiments.getAll());
        }
        return "original";
    }

    static void select(Context c, String identity, String mode) {
        if (identity == null || !identity.equals(installedRoot(c))) return;
        prefs(c).edit().putString(CHOICE_ROOT, identity).remove(ENABLED).apply();
        Gpu.experiments(c).edit().putString(MacExperiments.SURFACES, mode).apply();
    }

    static void forgetRoot(Context c) {
        Gpu.experiments(c).edit().remove(MacExperiments.SURFACES).apply();
        prefs(c).edit().remove(CHOICE_ROOT).remove(ENABLED).remove(RESULT_ROOT).remove(RESULT).apply();
    }

    static String summary(Context c) {
        String identity = installedRoot(c);
        SharedPreferences p = prefs(c);
        String record = identity != null && identity.equals(p.getString(RESULT_ROOT, null))
                ? p.getString(RESULT, "") : "";
        if (record.isEmpty()) return c.getString(R.string.settings_mac_ws_unverified);
        String requested = record.substring(0, record.indexOf(':'));
        String value = record.substring(record.indexOf(':') + 1);
        int description;
        switch (value) {
            case "compressed": description = R.string.settings_mac_ws_compressed; break;
            case "already-compressed": description = R.string.settings_mac_ws_already_compressed; break;
            case "linear": description = R.string.settings_mac_ws_linear; break;
            case "already-linear": description = R.string.settings_mac_ws_already_linear; break;
            case "original": description = R.string.settings_mac_ws_original; break;
            case "restored": description = R.string.settings_mac_ws_restored; break;
            case "external": description = R.string.settings_mac_ws_external; break;
            case "preparing": description = R.string.settings_mac_ws_preparing; break;
            default: description = R.string.settings_mac_ws_failed; break;
        }
        String text = c.getString(description);
        if (!requested.equals(mode(c, identity))) text += "\n" + c.getString(R.string.settings_mac_ws_pending);
        return text;
    }

    /** Called after ordinary fwprep job/repair, before launchd, even when disabled (restore). */
    static void prepare(Context c, File root, String identity, String mode) {
        if (identity == null || !identity.equals(rootIdentity(root))) {
            Log.w(TAG, "WindowServer preference skipped: macOS root identity unavailable or changed");
            prefs(c).edit().remove(RESULT_ROOT).remove(RESULT).apply();
            return;
        }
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
                result = MacExperiments.verifiedResult(new String(Files.readAllBytes(stdout.toPath()),
                        StandardCharsets.US_ASCII), mode);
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
