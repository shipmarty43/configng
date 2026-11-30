#!/bin/bash
# Run from the QA systemd target on a copy-on-write Trixie root.
set -eu
cd /run/qa
exec >result/ups.log 2>&1
trap 'rc=$?; echo "exit=$rc"; sync; systemctl poweroff --no-block' EXIT
uname -r
dpkg -i input/*.deb
if [[ -f input/dfr0528_battery.ko ]]; then insmod input/dfr0528_battery.ko; else modprobe dfr0528_battery; fi
if [[ -f /usr/lib/udev/rules.d/81-opi-a733-sx1262.rules ]]; then
    (
        set -e
        declare -A module_options=()
        script_dir=/opt/armbian-config-zero2w/bin
        source /opt/armbian-config-zero2w/lib/armbian-config/config.system.sh
        envfile=/boot/armbianEnv.txt
        cp "$envfile" /run/qa/original.env
        change_id() { sed -n 's/.*Backup: .*\/\(change\.[[:alnum:]]*\)$/\1/p'; }
        ups=$(module_ups_dfr0528 enable | tee /run/qa/enable-ups | change_id)
        shield=$(module_a733_io set sx1262-l76k on | tee /run/qa/enable-shield | change_id)
        [[ -n $ups && -n $shield && $ups != "$shield" ]]
        module_a733_io list
        _a733_io_cli "$envfile" compose-dtb /run/qa/configured.dtb
        [[ $(fdtget -t u /run/qa/configured.dtb /soc@3000000/twi@2510000 clock-frequency) == 100000 ]]
        module_a733_io rollback "$shield"
        module_a733_io rollback "$ups"
        cmp /run/qa/original.env "$envfile"
        echo 'PASS installed configurator selected both routes and restored original boot configuration'
    )
fi
insmod input/qa_i2c.ko
udevadm settle
systemctl start upower
shopt -s nullglob
batteries=(/sys/class/power_supply/dfr0528-*)
[[ ${#batteries[@]} == 1 ]]
b=${batteries[0]}
node=$(readlink -f "$b/device/of_node")
echo "OF=$node"
[[ $node == */soc@3000000/twi@2510000/ups@10 ]]
[[ $(cat "$b/status") == Unknown && $(cat "$b/present") == 1 ]]
path=$(upower -e | awk '/battery_dfr0528/ {print}')
[[ $path == /org/freedesktop/UPower/devices/battery_* ]]
prop() { busctl --system get-property org.freedesktop.UPower "$path" org.freedesktop.UPower.Device "$1"; }
check() {
    local pct=$1 uv=$2 volts=$3
    for _ in {1..40}; do
        if [[ $(cat "$b/capacity") == "$pct" && $(cat "$b/voltage_now") == "$uv" &&
              $(prop Percentage) == "d $pct" && $(prop Voltage) == "d $volts" ]]; then
            echo "$pct% $uv uV -> UPower $volts V; present=$(prop IsPresent)"
            [[ $(prop IsPresent) == 'b true' ]]
            return
        fi
        sleep 1
    done
    upower -i "$path"
    cat "$b/uevent"
    return 1
}
check 51 3593750 3.59375
echo Y >/sys/module/qa_i2c/parameters/second_sample
check 73 4000000 4
upower --version
mkdir -p /run/udev/rules.d
if [[ -f /usr/lib/udev/rules.d/81-opi-a733-sx1262.rules ]]; then
    cmp input/81-opi-a733-sx1262.rules /usr/lib/udev/rules.d/81-opi-a733-sx1262.rules
else
    install -m644 input/81-opi-a733-sx1262.rules /run/udev/rules.d/
fi
udevadm control --reload
insmod input/qa_gpio.ko
insmod input/qa_hat_spi.ko
udevadm settle
ls -l /sys/bus/spi/devices
udevadm info /sys/bus/spi/devices/spi3.0
[[ ! -e /dev/spidev3.1 ]]
level=/sys/module/qa_hat_spi/parameters/cs_raw
[[ $(cat "$level") == 1 ]]
input/check-spi
[[ $(cat "$level") == 1 ]]
echo 'PASS PB7 idle high before and after transfers, active low in every transfer'
[[ $(systemctl is-enabled serial-getty@ttyS0.service || :) =~ ^masked(-runtime)?$ ]]
if grep -q '^ttyS0 ' /proc/consoles; then exit 1; fi
echo 'PASS no Linux console on ttyS0 and getty masked before gpsd'
python3 input/check_gpsd_pty.py /usr/sbin/gpsd
echo PASS >result/ups.pass
