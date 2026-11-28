#!/bin/bash
# Exercise the packaged ARM64 modules on the actual kernel in a hardware-free guest.
set -euo pipefail
kernel=$(realpath "${1:?Armbian ARM64 kernel Image}")
modules=$(realpath "${2:?directory with packaged Waveshare kernel modules}")
here=$(dirname "$(realpath "$0")")
w=$(mktemp -d)
trap 'rm -rf "$w"' EXIT
mkdir -p "$w/guest"/{sys,proc}
"${CROSS_COMPILE-aarch64-linux-gnu-}gcc" -Os -static -s "$here/init.c" -o "$w/guest/init"
cp "$modules"/{rpi-panel-attiny-regulator,edt-ft5x06}.ko "$w/guest/"
(cd "$w/guest" && find . | cpio --quiet -o -H newc | gzip -1) > "$w/initrd.gz"
nonce=$(cat /proc/sys/kernel/random/uuid)
timeout --kill-after=4 65 "${QEMU:-qemu-system-aarch64}" -nodefaults -no-user-config \
    -machine virt,gic-version=3,memory-backend=ram -cpu cortex-a55 -smp 1 -m 384M \
    -object "memory-backend-file,id=ram,size=384M,mem-path=$w/ram,share=on" \
    -nic none -display none -monitor none -serial none -no-reboot \
    -kernel "$kernel" -initrd "$w/initrd.gz" -append "rdinit=/init panic=1 lcd_nonce=$nonce"
# Vendor kernel lacks a usable virt console. Read the nonce-bound guest result.
python3 - "$w/ram" "$nonce" <<'PY'
import mmap
import sys
with open(sys.argv[1], "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as ram:
    prefix = f"LCD16239 guest {sys.argv[2]} ".encode()
    index = ram.find(prefix)
    if index < 0:
        sys.exit("Guest did not complete the module check")
    result = ram[index + len(prefix):index + 192].partition(b"\0")[0].decode()
    if result != "6.6.98-vendor-sun60iw2 load-unload MCU=0 touch=0 DONE":
        sys.exit("Guest module check failed: " + result)
    print("PASS QEMU ARM64: " + result)
PY
