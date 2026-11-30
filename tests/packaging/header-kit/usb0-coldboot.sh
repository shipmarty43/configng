# Guest phase of the Zero 2W offline kit test. A fresh QEMU process boots each phase.
. /etc/os-release
[[ $VERSION_CODENAME == resolute && $(dpkg --print-architecture) == arm64 ]]
[[ $(tr -d '\0' </sys/firmware/devicetree/base/model) == 'Zero 2W USB0 dummy-hcd fixture' ]]
service=opi-zero2w-usb0.service
udc=/sys/class/udc/dummy_udc.1
gadget=/sys/kernel/config/usb_gadget/opi-zero2w-usb0
pref=/etc/armbian-config/usb0-function
boot_id=$(cat /proc/sys/kernel/random/boot_id)
if grep -Fxq "$boot_id" result/usb0-boots 2>/dev/null; then echo "Duplicate boot ID"; exit 1; fi
echo "$boot_id" >> result/usb0-boots
echo "Cold boot $phase: $boot_id"

check_support() {
    local deb name version
    for deb in "$1"/support/*.deb; do
        name=$(dpkg-deb -f "$deb" Package); version=$(dpkg-deb -f "$deb" Version)
        [[ $(dpkg-query -W -f='${db:Status-Status} ${Version}' "$name") == "installed $version" ]]
        echo "installed $name $version"
    done
}
check_usb_data() {
    udevadm settle --timeout=60
    python3 -B - <<'PY'
import runpy
check = runpy.run_path("/run/qa/input/exchange.py")["check"]
number, mac = check("acm+ncm")
assert mac and len(set(mac)) == 2
print("PASS host enumerated ACM+NCM, serial and UDP each exchanged both directions; devnum", number)
PY
    local f
    for f in strings/0x409/serialnumber functions/ncm.usb0/dev_addr functions/ncm.usb0/host_addr; do
        sha256sum "$gadget/$f"
    done > "result/$phase.usb-id"
}
auto_restored() {
    # Observe the packaged boot path before any configurator API call.
    # No udev trigger, modprobe, gadget construction, service start or restore here.
    [[ $(cat "$pref") == acm+ncm ]]
    for ((attempt=0; attempt<90; attempt++)); do
        if [[ -r $gadget/UDC && $(cat "$gadget/UDC") == dummy_udc.1 ]]; then break; fi
        sleep 1
    done
    udevadm settle --timeout=60
    cp /run/udev/qa-usb0-add.events "result/$phase.udev-add"
    cat "result/$phase.udev-add"
    udevadm info -q property "$udc" > "result/$phase.udc"
    journalctl -b --no-pager -o short-monotonic -u "$service" > "result/$phase.service"
    cat "result/$phase.service"
    # A successful oneshot can be garbage-collected by PID 1. Its monotonic
    # start and finish journal records survive that and subsequent udev changes.
    journalctl -b --no-pager -o json _PID=1 "UNIT=$service" > "result/$phase.unit.jsonl"
    python3 - "$phase" "$boot_id" "$service" <<'PYPROOF'
import json, sys
from pathlib import Path
phase, boot, unit = sys.argv[1:]
events=[l.split() for l in Path("result",phase+".udev-add").read_text().splitlines()]
target="/devices/platform/5100000.usb/dummy_udc.1/udc/dummy_udc.1"
assert any(e[:2]==["add",target] and unit in e[2:] for e in events), events
others=[e for e in events if e[1].endswith("/udc/dummy_udc.0")]
assert others and all(unit not in e[2:] for e in others), others
rows=[json.loads(l) for l in Path("result",phase+".unit.jsonl").read_text().splitlines()]
rows=[r for r in rows if r.get("_BOOT_ID")==boot.replace("-","") and r.get("UNIT")==unit]
def timestamp(message_id):
    return next(int(r["__MONOTONIC_TIMESTAMP"]) for r in rows if r.get("MESSAGE_ID")==message_id)
start=timestamp("7d4958e842da4a758f6c1cdc7b36dcc5")
end=timestamp("39f53479d3a045ac8e11786248231fbf")
assert 0 < start <= end
print(f"PASS PID 1 journal: start_us={start} finished_us={end} boot={boot}")
PYPROOF
    [[ $(cat "$gadget/UDC") == dummy_udc.1 ]]
    [[ -L $gadget/configs/c.1/acm.usb0 && -L $gadget/configs/c.1/ncm.usb0 ]]
    if udevadm info -q property /sys/class/udc/dummy_udc.0 | grep -q 'SYSTEMD_WANTS=.*opi-zero2w-usb0'; then
        echo "Unrelated UDC triggered the service"; exit 1
    fi
    [[ $(cat /sys/class/udc/dummy_udc.0/function) != opi-zero2w-usb0 ]]
    check_usb_data
    cmp result/select.usb-id "result/$phase.usb-id"
    cmp result/saved-usb0 "$pref"
    echo "PASS automatic ACM+NCM restore on $phase, persisted serial/MACs, real udev event and systemd invocation"
}
video=false
if [[ -f input/video.sh ]]; then source input/video.sh; video=true; fi
case "$phase" in
    install)
        verify_pkg "$original" "$stocksha"
        [[ ! -e $pref && ! -e $gadget && ! -e /opt/armbian-config-zero2w ]]
        boot_data > result/base.sha; cp /boot/armbianEnv.txt result/base.env
        if [[ -d input/previous ]]; then
            bash input/previous/apply.sh install
            check_support input/previous
            prev=(input/previous/support/armbian-config-zero2w_*.deb)
            next=(input/kit/support/armbian-config-zero2w_*.deb)
            dpkg --compare-versions "$(dpkg-deb -f "${prev[0]}" Version)" lt "$(dpkg-deb -f "${next[0]}" Version)"
        fi
        bash input/kit/apply.sh install
        check_support input/kit
        verify_pkg "$updated" "$patchedsha"
        verify_boot
        # Installing either kit alone leaves USB functions disabled.
        [[ ! -e $pref && ! -e $gadget ]]
        [[ -z $(dpkg --audit) ]]
        if $video; then
            python3 input/cvbs-menu.py
            "$io" cvbs status | jq -e '.selected=="pal" and .kernel_ready and (.composite_present|not)'
            record_video
        fi
        cp /boot/Image result/installed.Image
        if [[ -d input/previous ]]; then echo "PASS old kit upgraded to USB0 kit";
        else echo "PASS fresh offline kit install"; fi ;;
    select)
        # Stock and PWM use the same uname -r. Boot the newly installed Image
        # before loading its gadget modules from /lib/modules for the first time.
        symbols; verify_pkg "$updated" "$patchedsha"; check_support input/kit
        if $video; then check_boot_preserved; else verify_boot; fi
        [[ ! -e $pref && ! -e $gadget ]]
        if $video; then
            expect_standard PAL
            if [[ -f input/operator ]]; then browser_changes
            else kit_api module_usb_role function acm+ncm; "$io" cvbs set ntsc; fi
            record_video
        else kit_api module_usb_role function acm+ncm; fi
        [[ $(cat "$gadget/UDC") == dummy_udc.1 && $(cat "$pref") == acm+ncm ]]
        cp "$pref" result/saved-usb0
        check_usb_data
        echo "PASS ACM+NCM selected once on the booted PWM kernel" ;;
    downgrade)
        symbols
        verify_pkg "$updated" "$patchedsha"; check_support input/kit
        if $video; then check_boot_preserved; expect_standard NTSC; else verify_boot; fi
        auto_restored
        bash input/kit/apply.sh rollback-kernel
        verify_pkg "$original" "$stocksha"; verify_boot
        cmp result/saved-usb0 "$pref"
        if $video; then
            [[ ! -e /boot/overlay-user/opi-zero2w-cvbs.dtbo && ! -e /usr/lib/opi-zero2w-cvbs ]]
            echo "PASS rollback removed kernel-owned CVBS files and hook directory"
            record_video
            [[ -z $(cat result/video-next) ]]
        fi
        cp /boot/Image result/restored.Image
        echo "PASS byte-identical original kernel restored; ACM+NCM preference preserved" ;;
    restored)
        if symbols; then echo "Unexpected patched kernel"; exit 1; fi
        verify_pkg "$original" "$stocksha"; check_support input/kit; verify_boot
        auto_restored
        if $video; then
            "$io" cvbs status | jq -e '.selected=="hdmi" and (.kernel_ready|not) and (.composite_present|not)'
            if grep -q 'video=Composite-' /proc/cmdline; then exit 1; fi
            echo "PASS stock kernel cold boot, default HDMI and independent USB0 restore"
        fi
        [[ -z $(dpkg --audit) && $(wc -l < result/usb0-boots) == 4 ]]
        echo "PASS stock boot after rollback, complete installed kit and clean dpkg database" ;;
    *) exit 1 ;;
esac
