#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
p=dev.idroid.panel
libs=$(adb shell -n pm path "$p" | head -1 | sed -e 's/^package://' -e 's@/base.apk.*@/lib/arm64@')
[[ "$libs" == /data/app/*/lib/arm64 ]] || exit 2
opt=''
case ${1:-system} in
  system) ;;
  panvk) opt="--env IDROID_VULKAN_DRIVER_NAME=libvulkan_panfrost.so --env PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1 --env MESA_VK_ENABLE_SUBMIT_THREAD=1 --driver $libs" ;;
  *) exit 2 ;;
esac
d=$(adb shell -n "run-as $p mktemp -d cache/checkB.XXXXXX")
[[ $d =~ ^cache/checkB\.[[:alnum:]]{6}$ ]] || exit 1
trap 'adb shell -n "run-as $p rm -r $d"' EXIT
adb shell -n "run-as $p sh -c 'set -e; cd $d; export HOME=\$PWD XDG_CACHE_HOME=\$PWD TMPDIR=\$PWD MESA_SHADER_CACHE_DIR=\$PWD; timeout 5 $libs/libgpuhost.so $opt --env M2V_DUMP_SPIRV=1 --env REIMS_VGPU_LOG=info -v @idroid.checkB.\$\$'"
