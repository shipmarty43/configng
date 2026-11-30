#!/bin/bash
# Test-only connector. Optional distilled BTF is ambiguous for platform_device
# on this vendor configuration; DRM and module vermagic remain fully checked.
set -eu
headers=$(realpath "${1:?matching prepared kernel headers}")
mkdir "${2:?new build directory}"; dir=$(realpath "$2")
src=$(dirname "$(realpath "$0")")
cp "$src/qa_composite.c" "$dir/"
echo 'obj-m := qa_composite.o' >"$dir/Makefile"
make -s -j2 -C "$headers" M="$dir" ARCH=arm64 CROSS_COMPILE="${CROSS_COMPILE:-aarch64-linux-gnu-}" modules
"${CROSS_COMPILE:-aarch64-linux-gnu-}objcopy" --remove-section=.BTF --remove-section=.BTF.base "$dir/qa_composite.ko"
