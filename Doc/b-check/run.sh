#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
here=$(cd -- "$(dirname -- "$0")" && pwd)
test -f "$here/check" || { echo "Run build.sh first" >&2; exit 1; }
p=dev.idroid.panel
d=$(adb shell -n "run-as $p mktemp -d cache/checkB.XXXXXX")
[[ $d =~ ^cache/checkB\.[[:alnum:]]{6}$ ]] || exit 1
trap 'adb shell -n "run-as $p rm -r $d"' EXIT
adb shell -T "run-as $p sh -c 'cd $d && cat > check && chmod 700 check'" < "$here/check"
adb shell -n "run-as $p sh -c 'cd $d && export HOME=\$PWD XDG_CACHE_HOME=\$PWD TMPDIR=\$PWD M2V_DUMP_SPIRV=1 && ./check'"
