#!/bin/bash
# Build against prepared Armbian ARM64 headers. No installation or module loading.
set -euo pipefail
headers=$(realpath "${1:?prepared kernel headers directory}")
sources=$(realpath "${2:?directory containing the two pinned C files (see README)}")
output=$(realpath -m "${3:?package output directory}")
here=$(dirname "$(realpath "$0")")
release=$(cat "$headers/include/config/kernel.release")
[[ $release == 6.6.98-vendor-sun60iw2 ]] || { echo "Expected Zero 3W vendor 6.6.98 headers" >&2; exit 1; }
kernel_config=${4:-/boot/config-$release}
# The same vermagic is possible with incompatible struct layouts, e.g. after
# Armbian header setup silently drops BTF on a host without pahole.
check_config() {
	python3 - "$kernel_config" "$headers/include/config/auto.conf" <<'PY'
from pathlib import Path
import sys
def options(path):
    config = {}
    for line in Path(path).read_text().splitlines():
        if line.startswith("CONFIG_"):
            name, value = line.split("=", 1)
            config[name] = value.strip('"')
    return config
kernel, headers = map(options, sys.argv[1:])
versions = {"CONFIG_CC_VERSION_TEXT","CONFIG_GCC_VERSION","CONFIG_AS_VERSION","CONFIG_LD_VERSION","CONFIG_PAHOLE_VERSION"}
changed = sorted(k for k in (kernel.keys() | headers.keys()) - versions if kernel.get(k) != headers.get(k))
if changed:
    sys.exit("Header configuration differs from target kernel: " + ", ".join(changed))
PY
}
check_config
(
	cd "$sources"
	sha256sum -c "$here/sources.sha256"
)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
src="$work/modules"
pkg="$work/package"
docs="$pkg/usr/share/doc/opi-zero3w-waveshare-16239"
mkdir -p "$src" "$pkg/DEBIAN" "$docs/src" "$output"
cp "$sources/rpi-panel-attiny-regulator.c" "$sources/edt-ft5x06.c" "$src"
cp "$src"/*.c "$docs/src"
install -m644 /usr/share/common-licenses/GPL-2 "$docs/COPYING"
cp "$here"/{input-polling.patch,sources.sha256,build-package.sh,README.md,sun60i-a733-waveshare-16239.dts} "$docs/src"
patch -s -d "$src" -p1 < "$here/input-polling.patch"
echo 'obj-m := rpi-panel-attiny-regulator.o edt-ft5x06.o' > "$src/Makefile"
make -s -j2 -C "$headers" ARCH=arm64 CROSS_COMPILE="${CROSS_COMPILE-}" M="$src" modules
check_config
drivers="$pkg/lib/modules/$release/updates/waveshare-16239"
overlays="$pkg/boot/dtb-$release/allwinner/overlay"
mkdir -p "$drivers" "$overlays"
for module in "$src"/*.ko; do
	[[ $(modinfo -F vermagic "$module") == "$release "* ]]
	readelf -h "$module" | grep -q 'Machine:.*AArch64'
	install -m644 "$module" "$drivers/"
done
dtc -q -@ -I dts -O dtb -o "$overlays/sun60i-a733-waveshare-16239.dtbo" "$here/sun60i-a733-waveshare-16239.dts"
cat > "$pkg/DEBIAN/control" <<'CONTROL'
Package: opi-zero3w-waveshare-16239
Version: 0.1+6.6.98-2
Architecture: arm64
Maintainer: shipmarty43 <shipmarty43@users.noreply.github.com>
Depends: kmod, linux-image-vendor-sun60iw2 (= 26.11.3) | linux-image-vendor-sun60iw2 (= 26.11.3+pwm002.1)
Description: Waveshare 16239 DSI1 and TWI12 profile for Orange Pi Zero 3W
 Includes the panel overlay, ATtiny backlight/regulator and polled EDT touchscreen.
CONTROL
cat > "$pkg/DEBIAN/postinst" <<SCRIPT
#!/bin/sh
set -e
if [ "\$1" = configure ]; then depmod -a '$release'; fi
SCRIPT
cat > "$pkg/DEBIAN/postrm" <<SCRIPT
#!/bin/sh
set -e
if [ "\$1" = remove ] && [ -d '/lib/modules/$release/kernel' ]; then depmod -a '$release'; fi
SCRIPT
chmod 755 "$pkg/DEBIAN/postinst" "$pkg/DEBIAN/postrm"
dpkg-deb --root-owner-group --threads-max=1 --build "$pkg" "$output"
