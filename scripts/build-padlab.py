#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Local PadLab upgrade. No adb, install, guest data copy or key generation."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import urlparse
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/padlab"
KEYS = Path.home() / ".local/share/padlab/signing"
BACKUP = Path.home() / ".local/state/padlab/signing-backup"
PACKAGE = "dev.moon.padlab"
FWPREP = "lib/arm64-v8a/libfwprep.so"
BASE_SHA = "9ba070c3219b84fbe05c4b816082b4c075cf97fd69239fcdcf19f40a0f522732"
BOOT = """// SPDX-License-Identifier: GPL-3.0-or-later
package dev.moon.padlab;

import android.graphics.Canvas;
import android.graphics.Paint;

final class BootAnimation {
    static final float WIDTH = 232, TOP = -116, BOTTOM = 116, INTRO = 1.2f;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    void draw(Canvas c, float x, float y, float unit, float t) {
        c.save();
        c.translate(x, y);
        c.scale(unit, unit);
        paint.setColor(0xff73e2da);
        paint.setAlpha((int)(255 * Math.min(1f, t * 2)));
        c.drawCircle(0, 0, 110, paint);
        paint.setColor(0xff000000);
        c.drawCircle(43, -32, 96, paint);
        paint.setColor(0xffffbe67);
        c.drawCircle(53, -25, 13, paint);
        c.restore();
    }
}
"""
ICON = """<!-- SPDX-License-Identifier: GPL-3.0-or-later -->
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp" android:height="108dp" android:viewportWidth="108" android:viewportHeight="108">
    <path android:fillColor="#73E2DA" android:pathData="M58,26 A28,28 0,1 0,81 61 A24,24 0,0 1,58 26 Z"/>
    <path android:fillColor="#FFBE67" android:pathData="M67,35 L70,44 L79,47 L70,50 L67,59 L64,50 L55,47 L64,44 Z"/>
</vector>
"""


def sdk_dir():
    return Path(os.environ.get("ANDROID_HOME", Path.home() / "dev/env/android-sdk"))


def build_tool(name):
    found = shutil.which(name)
    if found:
        return found
    bt = sdk_dir() / "build-tools"
    if bt.is_dir():
        for ver in sorted(bt.iterdir(), reverse=True):
            cand = ver / name
            if cand.is_file():
                return str(cand)
    raise FileNotFoundError(f"Cannot find Android build tool: {name}")


def run(*cmd, cwd=ROOT, **kwargs):
    subprocess.run(cmd, cwd=cwd, check=True, **kwargs)


def output(*cmd):
    return subprocess.check_output(cmd, cwd=ROOT, text=True).strip()


def certificate(path):
    result = output(build_tool("apksigner"), "verify", "--print-certs", str(path))
    return next(line.split()[-1] for line in result.splitlines() if "certificate SHA-256 digest:" in line)


def fwprep_digest(binary):
    data = Path(binary).read_bytes()
    if (len(data) < 64 or data[:6] != b"\x7fELF\x02\x01"
            or int.from_bytes(data[18:20], "little") != 183
            or b"padlab-ws-v1" not in data or b"linear|compressed|original" not in data):
        raise ValueError("Expected the new Android arm64 fwprep with three-mode padlab-ws-v1")
    return hashlib.sha256(data).hexdigest()


def check_packaged_fwprep(apk, expected):
    with zipfile.ZipFile(apk) as z:
        if z.namelist().count(FWPREP) != 1 or hashlib.sha256(z.read(FWPREP)).hexdigest() != expected:
            raise ValueError("Signed APK does not contain the freshly built Android fwprep")


def signing_key():
    key, password = KEYS / "padlab.p12", KEYS / "pass"
    if not (key.is_file() and password.is_file()):
        raise ValueError("Signing material incomplete. Restore the original PadLab key.")
    if BACKUP.is_dir():
        for path in (key, password):
            if path.read_bytes() != (BACKUP / path.name).read_bytes():
                raise ValueError("Signing material differs from the local backup.")
    return key, password


def project(tmp):
    for name in ("build.gradle.kts", "settings.gradle.kts", "gradle.properties"):
        shutil.copy2(ROOT / name, tmp)
    (tmp / "kernel").symlink_to(ROOT / "kernel", target_is_directory=True)
    app = tmp / "app"
    shutil.copytree(ROOT / "app", app)
    for p in app.rglob("*"):
        if p.suffix not in {".java", ".kt", ".kts", ".pro", ".c", ".h", ".xml"}:
            continue
        s = p.read_text()
        for sep in (".", "/", "_"):
            s = s.replace("dev.idroid.panel".replace(".", sep), PACKAGE.replace(".", sep))
        if p.name == "AndroidManifest.xml":
            s = s.replace('android:label="iDroid"', 'android:label="PadLab"')
        elif p.name == "strings.xml":
            # Preserve names of the guest helper, upstream releases and trademark.
            s = re.sub(r'<string name="([^"]+)"[^>]*>.*?</string>',
                       lambda m: m[0] if m[1].startswith(("about_trademark", "share_", "helper_",
                                                          "folder_", "update_"))
                       else m[0].replace("iDroid", "PadLab"), s, flags=re.S)
        elif p.name == "MainActivity.java":
            s = s.replace("UpdateCheck.onLaunch(this);", "")
        elif p.name == "AboutPage.kt":
            start = s.index("        Section(listOf(update())),")
            s = s[:start] + s[s.index("        Section(\n            listOf(\n                web(", start):]
            s = s.replace('Text("iDroid",', 'Text("PadLab",')
        elif p.name == "BootAnimation.java":
            s = BOOT
        elif p.name in {"ic_launcher_foreground.xml", "ic_launcher_monochrome.xml"}:
            s = ICON
        elif p == app / "build.gradle.kts":
            s = s.replace('signingConfig = signingConfigs["debug"]', 'signingConfig = null')
        p.write_text(s)
    return app


def build(tmp, base):
    if hashlib.sha256(base.read_bytes()).hexdigest() != BASE_SHA:
        raise ValueError("Expected the official v0.14.1 APK")
    apksigner = build_tool("apksigner")
    aapt2 = build_tool("aapt2")
    zipalign = build_tool("zipalign")
    dexdump = build_tool("dexdump")
    run(apksigner, "verify", str(base))
    app = project(tmp)
    apk = tmp / "build/apk"
    libs = apk / "lib/arm64-v8a"
    libs.mkdir(parents=True)
    with zipfile.ZipFile(base) as z:
        for name in z.namelist():
            if name.startswith(("assets/", "lib/arm64-v8a/")):
                z.extract(name, apk)
    version = output("git", "rev-parse", "--short", "HEAD")
    code = int(output("git", "rev-list", "--count", "HEAD"))
    if code <= 1704:
        raise ValueError("Need full Git history and a version newer than 1704")
    (apk / "version.properties").write_text(f"name=PadLab-{version}\ncode={code}\n")
    (apk / "assets/revision.txt").write_text(f"PadLab {version}, guest assets v0.14.1\n")
    sdk = sdk_dir()
    ndk = Path(os.environ.get("ANDROID_NDK", sdk / "ndk/30.0.16248370"))
    tools = next((ndk / "toolchains/llvm/prebuilt").glob("*/bin"))
    cc = tools / "aarch64-linux-android29-clang"
    run(cc, "-O2", "-Wall", "-Wextra", "-shared", "-fPIC", "-o", libs / "libidroidpanel.so",
        app / "jni/display.c", app / "jni/video.c", "-landroid", "-lnativewindow", "-llog", "-ldl")
    panel_so = (libs / "libidroidpanel.so").read_bytes()
    if b"Java_dev_moon_padlab_DisplayLink_setSurface" not in panel_so or b"Java_dev_idroid_panel_" in panel_so:
        raise ValueError("libidroidpanel.so has unexpected JNI package symbols")
    for name, source in [("relay", ROOT / "tools/display-relay.c"), ("keygrab", app / "jni/keygrab.c")]:
        run(cc, "-O2", "-Wall", "-Wextra", "-fPIE", "-pie", "-o", libs / f"libidroid{name}.so", source)
    run(tools / "llvm-strip", "--strip-debug", "-o", libs / "libikernel.so", ROOT / "build/android/ikernel")
    run("./with-apfs.sh", "build", "-trimpath", "-ldflags=-s -w -X main.padLabBuild=1",
        "-o", libs / "libfwprep.so", ".", cwd=ROOT / "tools/fwprep",
        env=dict(os.environ, GOOS="android", GOARCH="arm64", CGO_ENABLED="1", CC=str(cc)))
    fwprep_sha = fwprep_digest(libs / "libfwprep.so")
    for file, name in [("bin/gpu-host", "gpuhost"), ("lib/libreims_vgpu.so", "reims_vgpu"),
                       ("bin/reims-vgpu-compile", "reims_vgpu_compile")]:
        run(tools / "llvm-strip", "-o", libs / f"lib{name}.so", ROOT / "build/gpu/host" / file)
    gpu = (libs / "libreims_vgpu.so").read_bytes()
    for flag in (b"M2V_SECONDARY_RENDER_PASS", b"REIMS_VGPU_COPIED_HEAP_ESCAPES", b"M2V_PLAIN_WRITE_BARRIERS",
                 b"REIMS_VGPU_RENDER_AREA_HINT", b"REIMS_VGPU_COHERENCE_BREAKDOWN", b"REIMS_VGPU_STAGING_TAIL",
                 b"M2V_TRACE_RENDER_AREA", b"M2V_PADLAB_AFBC", b"M2V_SHARED_AHB_POOL"):
        if flag not in gpu:
            raise ValueError(f"Missing GPU control {flag}")
    local_gradle = OUT / "gradle-9.9.4/bin/gradle"
    gradle = os.environ.get("PADLAB_GRADLE") or (str(local_gradle) if local_gradle.is_file() else str(ROOT / "gradlew"))
    gradle_env = dict(os.environ, ANDROID_HOME=str(sdk), ANDROID_SDK_ROOT=str(sdk))
    gradle_args = ["--max-workers=2", "--no-configuration-cache"]
    for scheme in ("http", "https"):
        proxy = os.environ.get(f"{scheme}_proxy") or os.environ.get(f"{scheme.upper()}_PROXY")
        if proxy:
            u = urlparse(proxy if "://" in proxy else f"http://{proxy}")
            if u.hostname and u.port:
                gradle_args.extend([f"-D{scheme}.proxyHost={u.hostname}", f"-D{scheme}.proxyPort={u.port}"])
    run(gradle, *gradle_args, ":app:assembleRelease", cwd=tmp, env=gradle_env)
    unsigned = tmp / "build/gradle/app/outputs/apk/release/app-release-unsigned.apk"
    aligned = tmp / "padlab-aligned.apk"
    run(zipalign, "-p", "-f", "4", str(unsigned), str(aligned))
    key, password = signing_key()
    signed = tmp / "padlab.apk"
    run(apksigner, "sign", "--ks", str(key), "--ks-pass", f"file:{password}",
        "--out", str(signed), str(aligned))
    run(apksigner, "verify", "--print-certs", str(signed))
    run(zipalign, "-c", "4", str(signed))
    prev = os.environ.get("PADLAB_PREVIOUS_APK")
    prev_apk = Path(prev).resolve() if prev else (ROOT.parent / "iDroid/build/padlab/integrated/padlab.apk")
    if not prev_apk.is_file():
        raise ValueError("Set PADLAB_PREVIOUS_APK to the previous PadLab APK to verify certificate continuity")
    if certificate(signed) != certificate(prev_apk):
        raise ValueError("Signing certificate changed")
    badging = output(aapt2, "dump", "badging", str(signed))
    if (f"package: name='{PACKAGE}' versionCode='{code}'" not in badging
            or "application-debuggable" not in badging
            or "application-label:'PadLab'" not in badging):
        raise ValueError("Unexpected package, version, label, or debuggable flag")
    check_packaged_fwprep(signed, fwprep_sha)
    with zipfile.ZipFile(signed) as z:
        names = z.namelist()
        expected_files = [
            p.relative_to(apk).as_posix()
            for p in apk.rglob("*")
            if p.is_file() and p.name != ".DS_Store" and p.relative_to(apk).parts[0] in {"lib", "assets"}
        ]
        for rel in expected_files:
            if names.count(rel) != 1:
                raise ValueError(f"Expected exactly one entry for {rel}")
        for file in libs.glob("*.so"):
            name = "lib/arm64-v8a/" + file.name
            if z.read(name) != file.read_bytes():
                raise ValueError(name)
        z.getinfo("assets/gpu-mac/reims-graphics.bundle/Contents/MacOS/reims-graphics")
        z.getinfo("assets/gpu-mac/reims-graphics.bundle/Contents/Resources/wire-version-3")
        dex_dir = tmp / "dex"
        dex_dir.mkdir()
        for name in names:
            if name.startswith("classes") and name.endswith(".dex"):
                dex_path = dex_dir / Path(name).name
                dex_path.write_bytes(z.read(name))
                dump = output(dexdump, str(dex_path))
                if re.search(r"Class descriptor.*Landroid/(net/wifi/IWifiManager|bluetooth/IBluetoothManager|app/IActivityManager)", dump):
                    raise ValueError(f"compile-only hidden-api stub leaked into {dex_path.name}")
    dest = OUT / f"PadLab-{code}-{version}.apk"
    signed.replace(dest)
    print(f"Packaged {FWPREP} SHA-256 {fwprep_sha}")
    print(dest, hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as work:
        build(Path(work), OUT / "base.apk")
