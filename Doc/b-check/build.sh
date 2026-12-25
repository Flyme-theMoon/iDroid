#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
here=$(cd -- "$(dirname -- "$0")" && pwd)
t=work/src/reims-vgpu/target/aarch64-linux-android/release/build
b=$ANDROID_NDK/toolchains/llvm/prebuilt/linux-x86_64/bin
args=()
for d in "$t"/*/*/out work/src/reims-vgpu/target/release/build/*/*/out; do args+=(-L "dependency=$d" -L "native=$d"); done
for name in reims_vgpu_vulkan metal2vulkan_runtime libc; do
 file=$(find "$t" -name "lib$name-*.rlib" | head -1)
 args+=(--extern "$name=$file" --extern "$name=${file%.rlib}.rmeta")
done
rustc --target aarch64-linux-android --edition 2024 -C lto=thin -C embed-bitcode=yes -C codegen-units=3 -C opt-level=2 -C strip=symbols -C linker="$b/aarch64-linux-android29-clang" "${args[@]}" -l android -l log -l dl "$here/check.rs" -o "$here/check"
