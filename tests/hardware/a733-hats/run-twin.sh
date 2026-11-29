#!/bin/bash
# Inputs are regular files only. All writable disks belong to this run.
set -euo pipefail
[[ $# == 8 ]] || { echo "Usage: $0 clean.img kernel.Image busybox qa-ecam.ko headers deb-directory driver.ko|helpers.deb new-work-dir (deb-directory: Trixie UPower, gpsd and their dependencies)" >&2; exit 2; }
for file in "$1" "$2" "$3" "$4" "$7"; do [[ -f $file ]]; done
clean=$(realpath "$1"); image=$(realpath "$2"); hdr=$(realpath "$5")
mkdir -m 700 "$8"; w=$(realpath "$8")
here=$(cd "$(dirname "$0")" && pwd); repo=$(realpath "$here/../../..")
q=${QEMU_SYSTEM_AARCH64:-qemu-system-aarch64}
mkdir -p "$w/early"/{bin,dev,proc,sys,newroot} "$w/input" "$w/module"
cp "$repo/hardware/a733-io/81-opi-a733-sx1262.rules" "$here/guest.sh" "$w/input/"
cp "$repo/hardware/gnss/"{opi_gnss,test_gnss,check_gpsd_pty}.py "$w/input/"
aarch64-linux-gnu-gcc -Wall -Werror -Os -static "$here/check-spi.c" -o "$w/input/check-spi"
 cp "$6"/*.deb "$7" "$w/input/"
if [[ -n ${HAT_QA_CONFIG:-} ]]; then cp "$HAT_QA_CONFIG" "$w/input"; fi
cp "$repo/tests/packaging/header-kit/qa_i2c.c" "$w/module/"
cp "$repo/tests/packaging/header-kit/qa_gpio.c" "$here/qa_hat_spi.c" "$w/module/"
echo 'obj-m := qa_i2c.o qa_gpio.o qa_hat_spi.o' >"$w/module/Makefile"
make -s -C "$hdr" ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- M="$w/module" modules
cp "$w/module/"*.ko "$w/input"
install -m 755 "$repo/tests/packaging/pwm-kernels/init" "$w/early/init"
cp "$3" "$w/early/bin/busybox"; cp "$4" "$w/early/qa-ecam.ko"
(cd "$w/early" && find . -print0 | cpio --null -o -H newc 2>/dev/null | gzip -1 >"$w/init.gz")
qemu-img create -q -f qcow2 -F raw -b "$clean" "$w/root.qcow2"
truncate -s 48M "$w/input.ext4"; mke2fs -q -F -t ext4 -m0 -L PWM_INPUT -d "$w/input" "$w/input.ext4"
truncate -s 12M "$w/result.ext4"; mke2fs -q -F -t ext4 -m0 -L PWM_RESULT "$w/result.ext4"
args=(-no-user-config -nodefaults -machine virt,gic-version=3 -cpu cortex-a55 -smp 2 -m 896M -nic none -display none -monitor none -serial none)
"$q" "${args[@]}" -machine "virt,dumpdtb=$w/virt.dtb"
fdtput -t s "$w/virt.dtb" / compatible linux,dummy-virt xunlong,orangepi-zero3w arm,sun60iw2p1
fdtput -p -c "$w/virt.dtb" /soc@3000000/twi@2510000
dtc -@ -o "$w/ups.dtbo" "$repo/share/armbian-config/overlays/opi-a733-dfr0528.dts"
dtc -q -@ -o "$w/stubs.dtbo" "$here/virt.dts"
dtc -q -@ -o "$w/shield.dtbo" "$repo/share/armbian-config/overlays/opi-a733-sx1262-l76k.dts"
fdtoverlay -i "$w/virt.dtb" -o "$w/fixture.dtb" "$w/stubs.dtbo" "$w/ups.dtbo" "$w/shield.dtbo"
timeout --kill-after=5 6m "$q" "${args[@]}" -no-reboot -dtb "$w/fixture.dtb" \
    -chardev "file,id=c,path=$w/serial" -device pci-serial,chardev=c -device qemu-xhci,id=hc \
    -drive "if=none,id=root,file=$w/root.qcow2,format=qcow2,cache=none" -device usb-storage,bus=hc.0,drive=root \
    -drive "if=none,id=in,file=$w/input.ext4,format=raw,readonly=on" -device usb-storage,bus=hc.0,drive=in \
    -drive "if=none,id=res,file=$w/result.ext4,format=raw" -device usb-storage,bus=hc.0,drive=res \
    -kernel "$image" -initrd "$w/init.gz" -append 'console=tty1 systemd.mask=serial-getty@ttyS0.service rdinit=/init panic=2 systemd.unit=pwm-qa.target fstab=no systemd.gpt_auto=0 systemd.mask=timers.target systemd.mask=armbian-zram-config.service systemd.mask=armbian-ramlog.service'
debugfs -R 'cat /ups.log' "$w/result.ext4" 2>/dev/null
[[ $(debugfs -R 'cat /ups.pass' "$w/result.ext4" 2>/dev/null) == PASS ]]
