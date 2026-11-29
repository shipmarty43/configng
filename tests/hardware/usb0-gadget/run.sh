#!/bin/bash
# Boot only QEMU virt with test-owned input files. No host USB or network passthrough.
set -euo pipefail
[[ $# == 5 ]] || { echo "Usage: $0 KERNEL.deb QA_DUMMY_HCD.ko ARM64_PYTHON_BUSYBOX.cpio.gz CONFIG.deb NEW_WORKDIR" >&2; exit 2; }
linux=$(realpath "$1"); dummy=$(realpath "$2"); base=$(realpath "$3"); config=$(realpath "$4")
mkdir -m 700 "$5"; w=$(realpath "$5"); here=$(dirname "$(realpath "$0")")
q=${QEMU_SYSTEM_AARCH64:-qemu-system-aarch64}
dpkg-deb -x "$linux" "$w/kernel"; dpkg-deb -x "$config" "$w/pkg"
rel=$(dpkg-deb -f "$linux" Armbian-Kernel-Version-Family)
[[ $(modinfo -F vermagic "$dummy") == "$rel "* ]]
g="$w/extra"; lib="/lib/modules/$rel"
mkdir -p "$g$lib/extra" "$g/qa" "$g/etc" "$g/usr/lib/systemd/system" "$g/opt/armbian-config-zero2w/bin" "$g/lib/udev/rules.d"
cp "$dummy" "$g$lib/extra/dummy_hcd.ko"
cp "$w/kernel$lib"/{modules.order,modules.builtin,modules.builtin.modinfo} "$g$lib/"
for name in configfs libcomposite usb_f_acm usb_f_ecm usb_f_ncm cdc_acm cdc_ether cdc_ncm; do
    modprobe -d "$w/kernel" -S "$rel" --show-depends "$name" > "$w/deps"
    while read -r op file _; do
        if [[ $op == insmod ]]; then path=${file#"$w/kernel"}; install -Dm644 "$file" "$g$path"; fi
    done < "$w/deps"
done
depmod -b "$g" "$rel"
prefix=opt/armbian-config-zero2w
for path in "$prefix/lib/armbian-config/config.system.sh" "$prefix/share/armbian-config/usb0_gadget.py" usr/lib/systemd/system/opi-zero2w-usb0.service usr/lib/udev/rules.d/80-opi-zero2w-usb0.rules; do
    install -Dm644 "$w/pkg/$path" "$g/$path"
done
cp "$here"/{init,api,exchange.py} "$g/qa/"
echo '0123456789abcdef0123456789abcdef' > "$g/etc/machine-id"
(cd "$g" && find . -print0 | cpio --null --quiet -o -H newc | gzip -1) > "$w/extra.gz"
cat "$base" "$w/extra.gz" > "$w/initrd.gz"
args=(-cpu cortex-a53 -smp 1 -m 384M -nodefaults -nic none -display none -monitor none)
"$q" -machine "virt,gic-version=3,dumpdtb=$w/base.dtb" "${args[@]}"
dtc -q -@ -I dts -O dtb -o "$w/usb.dtbo" "$here/virt.dts"
fdtoverlay -i "$w/base.dtb" -o "$w/usb.dtb" "$w/usb.dtbo"
timeout -k 5 180 "$q" -machine virt,gic-version=3 "${args[@]}" -no-reboot \
    -chardev "file,id=log,path=$w/console" -device pci-serial,chardev=log \
    -kernel "$w/kernel/boot/vmlinuz-$rel" -dtb "$w/usb.dtb" -initrd "$w/initrd.gz" \
    -append 'console=ttyS0,115200 rdinit=/qa/init panic=1' || { tail -45 "$w/console"; exit 1; }
grep -aE '^(PASS|FAIL|Traceback)' "$w/console" || :
grep -aq '^PASS-USB0-GADGET' "$w/console" || { tail -45 "$w/console"; exit 1; }
