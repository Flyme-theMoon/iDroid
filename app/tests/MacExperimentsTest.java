// SPDX-License-Identifier: GPL-3.0-or-later

package dev.idroid.panel;

import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Standalone test of the macOS experiment choices and gpu-host argument boundaries. */
public final class MacExperimentsTest {
    private static void check(boolean result) {
        if (!result) throw new AssertionError();
    }

    private static void expect(Map<String, Object> settings, String... flags) {
        List<String> actual = MacExperiments.hostFlags(settings, Collections.emptyList());
        if (!actual.equals(Arrays.asList(flags))) throw new AssertionError(actual);
    }

    public static void main(String[] args) {
        Map<String, Object> prefs = new HashMap<>();
        expect(prefs);
        check(MacExperiments.surfaces(prefs).equals("original"));
        for (String mode : new String[]{"linear", "compressed", "original"}) {
            prefs.put(MacExperiments.SURFACES, mode);
            check(MacExperiments.surfaces(prefs).equals(mode));
            expect(prefs);
        }
        prefs.put(MacExperiments.SURFACES, "unknown");
        check(MacExperiments.surfaces(prefs).equals("original"));
        String ws = "padlab-ws-v1 ";
        for (String mode : MacExperiments.MODES) {
            check(mode.equals(MacExperiments.verifiedResult(ws + mode + "\n", mode)));
            check(MacExperiments.verifiedResult(ws + mode + "\nextra", mode) == null);
            check(MacExperiments.verifiedResult("stale " + mode, mode) == null);
        }
        check(MacExperiments.verifiedResult(ws + "compressed", "linear") == null);
        check(MacExperiments.verifiedResult(ws + "linear", "compressed") == null);
        check("already-compressed".equals(MacExperiments.verifiedResult(ws + "already-compressed", "compressed")));
        check("restored".equals(MacExperiments.verifiedResult(ws + "restored", "original")));
        String[] names = {"A", "B", "C", "D"};
        for (int i = 0; i < names.length; i++) {
            prefs.put(MacExperiments.PROFILE, names[i]);
            expect(prefs, "--env", "REIMS_VGPU_COPIED_HEAP_ESCAPES=" + (i % 2),
                    "--env", "M2V_SECONDARY_RENDER_PASS=" + (1 - i / 2));
        }
        prefs.put(MacExperiments.PROFILE, "unknown");
        expect(prefs);
        prefs.put(MacExperiments.PROFILE, "auto");
        prefs.put(MacExperiments.AFBC, "private");
        expect(prefs, "--env", "M2V_PADLAB_AFBC=private");
        prefs.put(MacExperiments.AFBC, "allow");
        expect(prefs, "--env", "M2V_PADLAB_AFBC=allow");
        prefs.put(MacExperiments.AFBC, "unknown");
        expect(prefs);
        prefs.put(MacExperiments.AFBC, "default");
        prefs.put(MacExperiments.AHB_POOL, true);
        expect(prefs, "--env", "M2V_SHARED_AHB_POOL=1");
        prefs.put(MacExperiments.AHB_POOL, false);
        expect(prefs);
        prefs.put(MacExperiments.BARRIERS, true);
        expect(prefs, "--env", "M2V_PLAIN_WRITE_BARRIERS=1");
        prefs.put(MacExperiments.FULL_AREA, true);
        prefs.put(MacExperiments.TAIL, true);
        prefs.put(MacExperiments.COHERENCE, true);
        expect(prefs, "--env", "M2V_PLAIN_WRITE_BARRIERS=1",
                "--env", "REIMS_VGPU_RENDER_AREA_HINT=0",
                "--env", "REIMS_VGPU_STAGING_TAIL=1",
                "--env", "REIMS_VGPU_COHERENCE_BREAKDOWN=1");
        prefs.put(MacExperiments.AHB_POOL, true);
        expect(prefs, "--env", "M2V_PLAIN_WRITE_BARRIERS=1",
                "--env", "REIMS_VGPU_RENDER_AREA_HINT=0",
                "--env", "REIMS_VGPU_STAGING_TAIL=1",
                "--env", "M2V_SHARED_AHB_POOL=1",
                "--env", "REIMS_VGPU_COHERENCE_BREAKDOWN=1");
        List<String> custom = Collections.unmodifiableList(Arrays.asList("-v", "--env", "M2V_PLAIN_WRITE_BARRIERS=0"));
        check(MacExperiments.hostFlags(prefs, custom).equals(custom));
        prefs.put(MacExperiments.MANUAL, false);
        check(MacExperiments.hostFlags(prefs, custom).equals(MacExperiments.hostFlags(prefs, Collections.emptyList())));
        prefs.clear();
        check(MacExperiments.hostFlags(prefs, custom).equals(custom));
        prefs.put(MacExperiments.TRACE, true);
        expect(prefs, "--trace-draws", "--trace-frames", "--trace-pipelines",
                "--env", "M2V_TRACE_PASSES=1", "--env", "M2V_TRACE_RENDER_AREA=1",
                "--env", "M2V_DUMP_SPIRV=1", "--env", "REIMS_VGPU_LOG=warn,reims_vgpu::graphics=info");
        prefs.put(MacExperiments.TRACE, false);
        expect(prefs);

        // R1 must ignore the old file and request D even on a different driver.
        prefs.clear();
        prefs.put(MacExperiments.PROFILE, "D");
        prefs.put(MacExperiments.MANUAL, false);
        check(MacExperiments.surfaces(prefs).equals("original"));
        check(!MacExperiments.manual(prefs, true));
        check(MacExperiments.hostFlags(prefs, custom).equals(Arrays.asList(
                "--env", "REIMS_VGPU_COPIED_HEAP_ESCAPES=1", "--env", "M2V_SECONDARY_RENDER_PASS=0")));
    }
}
