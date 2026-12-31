#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build PadLab locally with the installed build's guest assets and native payload.
Pass --gpu-host build/gpu/host to opt into a rebuilt host and its matching libraries.
Never installs, updates or reads data from either app.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/padlab"
ORIGINAL = "dev.idroid.panel"
PACKAGE = "dev.moon.padlab"
KEYS = Path.home() / ".local/share/padlab/signing"
BACKUP = Path.home() / ".local/state/padlab/signing-backup"
# Local baseline 0.12.0-194-g873056e7. Re-evaluate guest/host ABI before
# accepting a different base; repackaging a foreign payload would trust it.
BASE_SHA256 = "74cd7ae62e660328e59d56d77a9596e036c8ae77f0a76292038d9d974c1b2a44"
FWPREP = "lib/arm64-v8a/libfwprep.so"
PANEL = "lib/arm64-v8a/libidroidpanel.so"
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


def run(*args):
    subprocess.run(args, check=True)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def fwprep_digest(binary):
    data = binary.read_bytes()
    if (len(data) < 64 or data[:6] != b"\x7fELF\x02\x01"
            or int.from_bytes(data[18:20], "little") != 183
            or b"padlab-ws-v1" not in data or b"linear|compressed|original" not in data):
        raise ValueError("Expected the new Android arm64 fwprep with three-mode padlab-ws-v1")
    return hashlib.sha256(data).hexdigest()


def check_packaged_fwprep(apk, expected):
    with zipfile.ZipFile(apk) as z:
        if z.namelist().count(FWPREP) != 1 or hashlib.sha256(z.read(FWPREP)).hexdigest() != expected:
            raise ValueError("Signed APK does not contain the freshly built Android fwprep")


def supports_experiments(host):
    # A base-only repack or a previous GPU build cannot run the new controls.
    if not host:
        return False
    library = (host / "lib/libreims_vgpu.so").read_bytes()
    return all(key in library for key in (
        b"M2V_PLAIN_WRITE_BARRIERS", b"REIMS_VGPU_STAGING_TAIL",
        b"REIMS_VGPU_COPIED_HEAP_ESCAPES", b"M2V_SECONDARY_RENDER_PASS",
        b"REIMS_VGPU_RENDER_AREA_HINT", b"REIMS_VGPU_COHERENCE_BREAKDOWN",
        b"M2V_TRACE_RENDER_AREA"))


def prepare(app, experiments=False):
    shutil.copytree(ROOT / "app", app)
    for path in app.rglob("*"):
        if path.suffix not in {".java", ".xml", ".c", ".h"}:
            continue
        s = path.read_text()
        for sep in (".", "/", "_"):
            s = s.replace(ORIGINAL.replace(".", sep), PACKAGE.replace(".", sep))
        if path.name == "AndroidManifest.xml":
            s = s.replace('android:label="iDroid"', 'android:label="PadLab"')
        elif path.name == "mac_experiments.xml" and not experiments:
            s = s.replace('name="mac_experiments_available">true', 'name="mac_experiments_available">false')
        elif path.name == "strings.xml":
            # Preserve names of the guest helper, upstream releases and trademark.
            s = re.sub(r'<string name="([^"]+)"[^>]*>.*?</string>',
                       lambda m: m[0] if m[1].startswith(("about_trademark", "share_", "helper_",
                                                          "folder_", "update_"))
                       else m[0].replace("iDroid", "PadLab"), s, flags=re.S)
        elif path.name == "SettingsActivity.java":
            s = s.replace('label(head, "iDroid",', 'label(head, "PadLab",')
            # Keep upstream source, notices and release links, but do not
            # present an upstream APK as an update for a local application.
            start = s.index("        LinearLayout g = group(null);\n        updateDetail = row(g, getString(R.string.settings_update)")
            end = s.index("        paragraph(getString(R.string.about_body))", start)
            s = s[:start] + s[end:].replace("        g = group(null);", "        LinearLayout g = group(null);", 1)
        elif path.name == "MainActivity.java":
            # Upstream releases target a different application identity.
            s = s.replace("UpdateCheck.onLaunch(this);", "")
        elif path.name == "BootAnimation.java":
            s = BOOT
        elif path.name in {"ic_launcher_foreground.xml", "ic_launcher_monochrome.xml"}:
            s = ICON
        path.write_text(s)


def signing_key():
    KEYS.mkdir(mode=0o700, parents=True, exist_ok=True)
    key, password = KEYS / "padlab.p12", KEYS / "pass"
    if not key.exists() and not password.exists():
        if BACKUP.exists():
            raise SystemExit("Restore the saved PadLab signing directory before rebuilding.")
        with password.open("x") as f:
            f.write(secrets.token_hex(32) + "\n")
        run("keytool", "-genkeypair", "-keystore", key, "-storetype", "PKCS12",
            "-storepass:file", password, "-alias", "padlab", "-keyalg", "RSA",
            "-keysize", "3072", "-validity", "10000", "-dname", "CN=PadLab Local")
    if not (key.is_file() and password.is_file()):
        raise SystemExit("Signing material incomplete. Restore the original PadLab key.")
    if not BACKUP.exists():
        shutil.copytree(KEYS, BACKUP)
    for path in (key, password):
        if path.read_bytes() != (BACKUP / path.name).read_bytes():
            raise SystemExit("Signing material differs from the local backup.")
    return key, password


def build(opts, tmp):
    sdk = Path(os.environ.get("ANDROID_HOME", Path.home() / "dev/env/android-sdk"))
    ndk = Path(os.environ.get("ANDROID_NDK", sdk / "ndk/29.0.14206865"))
    jar = next((sdk / "platforms" / v / "android.jar" for v in ("android-37.0", "android-37")
                if (sdk / "platforms" / v / "android.jar").is_file()))
    tools = ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin"
    base = opts.base
    if hashlib.sha256(base.read_bytes()).hexdigest() != BASE_SHA256:
        raise SystemExit("Base APK differs from the verified tablet baseline.")
    cert = output("apksigner", "verify", "--print-certs", base)
    if "package: name='dev.idroid.panel' " not in output("aapt2", "dump", "badging", base):
        raise SystemExit("Unexpected base package")
    print(next(line for line in cert.splitlines() if "SHA-256" in line))
    app = tmp / "app"
    experiments = supports_experiments(opts.gpu_host)
    if not experiments:
        print("Only WindowServer controls available. Rebuild lib and host and pass --gpu-host for experiment controls.")
    prepare(app, experiments)
    (tmp / "kernel").symlink_to(ROOT / "kernel", target_is_directory=True)
    version = output("git", "-C", ROOT, "rev-parse", "--short", "HEAD")
    code = output("git", "-C", ROOT, "rev-list", "--count", "HEAD")
    for name in ("gen", "hidden", "classes", "dex"):
        (tmp / name).mkdir()
    apk = tmp / "base.apk"
    run("aapt2", "compile", "--dir", app / "res", "-o", tmp / "res.zip")
    run("aapt2", "link", "--debug-mode", "-o", apk, "-I", jar, "--manifest",
        app / "AndroidManifest.xml", "--java", tmp / "gen", "--version-code", code,
        "--version-name", f"PadLab-{version}", tmp / "res.zip")
    jars = sorted((app / "libs/runtime").glob("*.jar"))
    javac = ["javac", "--release", "8", "-Xlint:-options"]
    run(*javac, "-cp", jar, "-d", tmp / "hidden", *(app / "hidden-api").rglob("*.java"))
    cp = os.pathsep.join(map(str, [jar, tmp / "hidden", *jars]))
    run(*javac, "-cp", cp, "-d", tmp / "classes", *(app / "src").rglob("*.java"),
        *(tmp / "gen").rglob("*.java"))
    run("d8", "--lib", jar, "--min-api", "26", "--output", tmp / "dex",
        *sorted((tmp / "classes").rglob("*.class")), *jars)
    run(tools / "aarch64-linux-android29-clang", "-O2", "-shared", "-fPIC", "-o", tmp / "panel.so",
        app / "jni/display.c", app / "jni/video.c", "-landroid", "-lnativewindow", "-llog", "-ldl")
    # Never silently reuse the old APK's helper. Build from the same checkout
    # as the Java caller: a new flag passed to an old "job" can break startup.
    run(ROOT / "scripts/build-fwprep.sh", "android")
    fwprep = ROOT / "build/android/fwprep"
    fwprep_sha = fwprep_digest(fwprep)
    replacements = {PANEL: tmp / "panel.so", FWPREP: fwprep}
    if opts.gpu_host:
        for path, name in [("bin/gpu-host", "libgpuhost.so"), ("lib/libreims_vgpu.so", "libreims_vgpu.so"),
                           ("bin/reims-vgpu-compile", "libreims_vgpu_compile.so")]:
            run(tools / "llvm-strip", "-o", tmp / name, opts.gpu_host / path)
            replacements["lib/arm64-v8a/" + name] = tmp / name
    with zipfile.ZipFile(base) as src, zipfile.ZipFile(apk, "a", zipfile.ZIP_DEFLATED) as dst:
        for name in [*replacements, "lib/arm64-v8a/libikernel.so", "lib/arm64-v8a/libgpuhost.so",
                     "assets/gpu-mac/reims-graphics.bundle/Contents/MacOS/reims-graphics"]:
            src.getinfo(name)
        for name in src.namelist():
            if name in replacements:
                dst.write(replacements[name], name)
            elif name == "assets/revision.txt":
                dst.writestr(name, f"PadLab {version}, payload {src.read(name).decode().strip()}\n")
            elif name.startswith(("assets/", "lib/arm64-v8a/")):
                dst.writestr(name, src.read(name))
        if opts.with_transfer:
            subprocess.run(["go", "build", "-trimpath", "-ldflags=-s -w",
                            "-o", tmp / "libpadcopy.so", "."], check=True,
                           cwd=ROOT / "scripts/padlab-copy",
                           env=dict(os.environ, GOOS="linux", GOARCH="arm64", CGO_ENABLED="0"))
            dst.write(tmp / "libpadcopy.so", "lib/arm64-v8a/libpadcopy.so")
        for dex in (tmp / "dex").glob("*.dex"):
            dst.write(dex, dex.name)
    run("zipalign", "4", apk, tmp / "aligned.apk")
    key, password = signing_key()
    signed = tmp / "padlab.apk"
    run("apksigner", "sign", "--ks", key, "--ks-pass", f"file:{password}",
        "--out", signed, tmp / "aligned.apk")
    run("apksigner", "verify", "--print-certs", signed)
    if f"package: name='{PACKAGE}' " not in output("aapt2", "dump", "badging", signed):
        raise SystemExit("Bad application ID")
    check_packaged_fwprep(signed, fwprep_sha)
    print(f"Packaged {FWPREP} SHA-256 {fwprep_sha}")
    result = OUT / ("padlab-transfer.apk" if opts.with_transfer else "padlab.apk")
    signed.replace(result)
    print(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=OUT / "installed.apk")
    parser.add_argument("--gpu-host", type=Path)
    parser.add_argument("--with-transfer", action="store_true",
                        help="Include the one-shot copy tool in a separate temporary APK")
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as work:
        build(parser.parse_args(), Path(work))
