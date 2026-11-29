#!/bin/bash
# Exercise the configurator's normal atomic writer against a real distribution /boot.
set -euo pipefail
source_boot=$(realpath "${1:?directory with armbianEnv.txt, boot.scr and dtb/allwinner}")
repo=$(realpath "$(dirname "$0")/../../..")
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
export PYTHONDONTWRITEBYTECODE=1
root="$t/boot"; mkdir -p "$root/overlay-user" "$t/live"
ln -s "$source_boot/dtb" "$root/dtb"
cp "$source_boot/"{armbianEnv.txt,boot.scr} "$root/"
echo -ne 'xunlong,orangepi-zero3w\0arm,sun60iw2p1\0' >"$t/live/compatible"
declare -A module_options=()
for m in ups_dfr0528 devicetree_overlays a733_io; do source "$repo/tools/modules/system/module_$m.sh"; done
script_dir="$repo/tools"
_ups_dfr_boot() { echo "$t/boot"; }
_ups_dfr_dt() { echo "$t/live"; }
_ups_dfr_driver() { return 1; }
envfile="$root/armbianEnv.txt"
reject() {
    cp "$envfile" "$t/before-reject"
    if "$@" >"$t/error" 2>&1; then echo "Unexpected success: $*" >&2; exit 1; fi
    cmp "$envfile" "$t/before-reject"
}
reject module_ups_dfr0528 enable
_ups_dfr_driver() { return 0; }
module_ups_dfr0528 enable
_a733_io_cli "$envfile" compose-dtb "$t/ups.dtb"
[[ $(fdtget -t u "$t/ups.dtb" /soc@3000000/twi@2510000 clock-frequency) == 100000 ]]
reject module_a733_io set spi2 on
reject module_a733_io set uart2 rtscts
snap=$(ls -td "$envfile".a733-io-backups/change.* | head -1)
module_a733_io rollback "${snap##*/}"
cmp "$envfile" "$source_boot/armbianEnv.txt"
module_a733_io set i2c0 400000
module_ups_dfr0528 enable
reject module_a733_io default i2c0
cp "$envfile" "$t/pre-hat"
module_a733_io set sx1262-l76k on
snap=$(ls -td "$envfile".a733-io-backups/change.* | head -1)
cp "$envfile" "$t/post-hat"
module_a733_io set sx1262-l76k on
cmp "$envfile" "$t/post-hat"
for port in i2c1 i2c2 i2c3; do reject module_a733_io set "$port" 400000; done
reject module_a733_io set spi3-cs1 500000 0
_a733_io_cli "$envfile" compose-dtb "$t/both.dtb"
PYTHONPATH="$repo/share/armbian-config" python3 - "$t/both.dtb" <<'PY'
import sys
from pathlib import Path
import a733_io as io
import a733_hats as hats
import a733_panel as panel
n = io.read_tree(Path(sys.argv[1]))
assert io.cells(n[hats.TWI]["clock-frequency"]) == [400000]
inv = panel.inventory(n)
radio, = [r for r in inv["rows"] if r["bus"] == "SPI3"]
assert (radio["cs"], radio["pin"], radio["pad"]) == (0, 40, "PB7")
pins = {p["pin"]: {o["path"] for o in p["owners"]} for p in inv["pins"]}
assert pins[24] == {io.CAMERA} and hats.SPI not in pins[26]
assert pins[8] == pins[10] == {hats.UART}
print("PASS shared TWI0 at 400 kHz, native CS pads retained, exclusive CS40, UART0 pins 8/10")
PY
module_a733_io rollback "${snap##*/}"
cmp "$envfile" "$t/pre-hat"
module_a733_io set sx1262-l76k on
module_a733_io default sx1262-l76k
python3 - "$t/pre-hat" "$envfile" <<'PY'
from pathlib import Path
import sys
def vars(path):
    return dict(line.split('=',1) for line in Path(path).read_text().splitlines() if '=' in line)
assert vars(sys.argv[1]) == vars(sys.argv[2])
PY
module_ups_dfr0528 disable
_a733_io_cli "$envfile" compose-dtb "$t/no-ups.dtb"
[[ $(fdtget -t u "$t/no-ups.dtb" /soc@3000000/twi@2510000 clock-frequency) == 400000 ]]
if fdtget -p "$t/no-ups.dtb" /soc@3000000/twi@2510000/ups@10 >/dev/null 2>&1; then exit 1; fi
module_a733_io set i2c1 100000
reject module_a733_io set sx1262-l76k on
# A disabled bus can already contain an address reservation from a foreign overlay.
cp "$source_boot/armbianEnv.txt" "$envfile"
printf '/dts-v1/; /plugin/; &twi0 { sensor@10 { compatible="test,other"; reg=<16>; }; };' |
    dtc -q -@ -o "$root/overlay-user/other.dtbo"
echo 'user_overlays=other' >> "$envfile"
reject module_ups_dfr0528 enable
cp "$source_boot/armbianEnv.txt" "$envfile"
echo 'extraboardargs=console=ttyS0,115200' >> "$envfile"
reject module_a733_io set sx1262-l76k on
echo 'PASS conflicting 0x10 client and foreign serial boot arguments rejected'
echo 'PASS refused conflicts without writes, rollback and direct disable restore console and shared bus'
