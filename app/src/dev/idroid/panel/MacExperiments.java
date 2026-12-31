// SPDX-License-Identifier: GPL-3.0-or-later

package dev.idroid.panel;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;

/** macOS-only boot choices. The original arguments file is never edited. */
final class MacExperiments {
    static final String PREFS = "mac_experiments";
    static final String MANUAL = "manual";
    static final String PROFILE = "profile";
    static final String AFBC = "afbc";
    static final String SURFACES = "surfaces";
    static final String BARRIERS = "barriers";
    static final String FULL_AREA = "full_area";
    static final String TAIL = "tail";
    static final String AHB_POOL = "ahb_pool";
    static final String COHERENCE = "coherence";
    static final String TRACE = "trace";

    static final String[] PROFILES = {"auto", "A", "B", "C", "D"};
    static final String[] AFBC_MODES = {"default", "private", "allow"};
    static final String[] MODES = {"original", "linear", "compressed"};

    private MacExperiments() {}

    static int selection(String[] options, Object selected) {
        for (int i = 1; i < options.length; i++) if (options[i].equals(selected)) return i;
        return 0;
    }

    static String surfaces(Map<String, ?> prefs) {
        return MODES[selection(MODES, prefs.get(SURFACES))];
    }

    private static final String PREFIX = "padlab-ws-v1 ";

    // Only accept the protocol's one canonical success line for the requested mode.
    // An older helper may succeed at something unrelated or print a usage message.
    static String verifiedResult(String line, String mode) {
        if (!line.startsWith(PREFIX)) return null;
        String result = line.substring(PREFIX.length());
        if (result.endsWith("\n")) result = result.substring(0, result.length() - 1);
        if (mode.equals("linear") || mode.equals("compressed")) {
            return result.equals(mode) || result.equals("already-" + mode) || result.equals("external")
                    ? result : null;
        }
        if (!mode.equals("original")) return null;
        return result.equals("original") || result.equals("restored") || result.equals("external")
                ? result : null;
    }

    static boolean manual(Map<String, ?> prefs, boolean filePresent) {
        return filePresent && !Boolean.FALSE.equals(prefs.get(MANUAL));
    }

    static List<String> hostFlags(Map<String, ?> prefs, List<String> fileArgs) {
        if (manual(prefs, !fileArgs.isEmpty())) return fileArgs;
        List<String> args = new ArrayList<>();
        int profile = selection(PROFILES, prefs.get(PROFILE));
        if (profile != 0) {
            String name = PROFILES[profile];
            boolean copied = name.equals("B") || name.equals("D");
            boolean secondary = name.equals("A") || name.equals("B");
            Collections.addAll(args, "--env", "REIMS_VGPU_COPIED_HEAP_ESCAPES=" + (copied ? 1 : 0),
                    "--env", "M2V_SECONDARY_RENDER_PASS=" + (secondary ? 1 : 0));
        }
        int afbc = selection(AFBC_MODES, prefs.get(AFBC));
        if (afbc != 0)
            Collections.addAll(args, "--env", "M2V_PADLAB_AFBC=" + AFBC_MODES[afbc]);
        if (Boolean.TRUE.equals(prefs.get(BARRIERS)))
            Collections.addAll(args, "--env", "M2V_PLAIN_WRITE_BARRIERS=1");
        if (Boolean.TRUE.equals(prefs.get(FULL_AREA)))
            Collections.addAll(args, "--env", "REIMS_VGPU_RENDER_AREA_HINT=0");
        if (Boolean.TRUE.equals(prefs.get(TAIL)))
            Collections.addAll(args, "--env", "REIMS_VGPU_STAGING_TAIL=1");
        if (Boolean.TRUE.equals(prefs.get(AHB_POOL)))
            Collections.addAll(args, "--env", "M2V_SHARED_AHB_POOL=1");
        if (Boolean.TRUE.equals(prefs.get(COHERENCE)))
            Collections.addAll(args, "--env", "REIMS_VGPU_COHERENCE_BREAKDOWN=1");
        if (Boolean.TRUE.equals(prefs.get(TRACE)))
            Collections.addAll(args, "--trace-draws", "--trace-frames", "--trace-pipelines",
                    "--env", "M2V_TRACE_PASSES=1", "--env", "M2V_TRACE_RENDER_AREA=1",
                    "--env", "M2V_DUMP_SPIRV=1",
                    "--env", "REIMS_VGPU_LOG=warn,reims_vgpu::graphics=info");
        return args;
    }
}
