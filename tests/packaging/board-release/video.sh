# Included only by the combined H618 release fixture.
io=/opt/armbian-config-zero2w/bin/opi-board-io
expect_standard() {
    local std=$1
    python3 - <<'PYGPIO'
import wiringpi_zero2w as gpio
mapping = {pin: (number, name) for pin, number, name in gpio.header_map()}
assert len(mapping) == 28 and mapping[40] == (259, "PI3") and gpio.native_pin(3) == 264
print("PASS packaged H618 WiringPi native library and Python 40-pin mapping")
PYGPIO
    grep -Fqw "video=Composite-1:$std" /proc/cmdline
    "$io" cvbs status | jq -e '.kernel_ready and (.composite_present | not)' >/dev/null
    modprobe drm_shmem_helper
    insmod input/qa_composite.ko
    udevadm settle
    "$io" cvbs status | tee "result/$phase.drm" | jq -e --arg s "$std" '.composite_present and (.tv_standards | [.[]] == [$s])'
    echo "PASS real DRM Composite connector inherited $std from the saved boot selection"
}
record_video() {
    local assignment
    assignment=$(sed -n '/^extraargs=/{s/^extraargs=//;p;}' /boot/armbianEnv.txt | tr ' ' '\n' | grep '^video=Composite-1:' || :)
    case "$assignment" in ''|video=Composite-1:PAL|video=Composite-1:NTSC) ;; *) return 1;; esac
    printf '%s\n' "$assignment" > result/video-next
}
check_boot_preserved() {
    PYTHONPATH=/opt/armbian-config-zero2w/share/armbian-config python3 - <<'PY'
from pathlib import Path
from cvbs_profile import edited, config
base = config(Path("result/base.env").read_text())
now = config(edited(Path("/boot/armbianEnv.txt").read_text(), "hdmi", retire=True))
assert base == now, (base.keys() ^ now.keys())
PY
    grep -v '  /boot/armbianEnv.txt$' result/base.sha | sha256sum -c -
}
browser_changes() {
    # The USB Ethernet link is QEMU user-mode networking with restrict=on
    # and one localhost-only forward. The CDC gadget under test is independent.
    modprobe cdc_ether; modprobe rndis_host
    udevadm settle
    local nic= iface idx
    for iface in /sys/class/net/*; do
        if [[ $(cat "$iface/address") == 52:54:00:33:12:76 ]]; then nic=${iface##*/}; fi
    done
    if [[ -z $nic ]]; then
        for iface in /sys/class/net/*; do
            if [[ $(readlink -f "$iface/device/driver" | xargs basename) =~ ^(cdc_ether|rndis_host)$ ]]; then nic=${iface##*/}; break; fi
        done
    fi
    test -n "$nic"
    ip link set "$nic" up
    ip addr replace 10.0.2.15/24 dev "$nic"
    openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost -keyout /run/qa/key -out /run/qa/cert >/dev/null 2>&1
    mkdir -p /run/qa/web
    cp /run/qa/{key,cert} /run/qa/web/; chown -R nobody:nogroup /run/qa/web; chmod 700 /run/qa/web
    echo 'nobody ALL=(root) NOPASSWD: /opt/armbian-config-zero2w/bin/opi-board-io' >/etc/sudoers.d/opi-web-qa
    chmod 440 /etc/sudoers.d/opi-web-qa
    export OPI_WEB_TOKEN=$(cat input/viewer) OPI_WEB_OPERATOR_TOKEN=$(cat input/operator)
    runuser -u nobody -- /usr/bin/opi-board-web --host 10.0.2.15 --port 5000 --tls-cert /run/qa/web/cert --tls-key /run/qa/web/key >result/chromium-server.log 2>&1 &
    local server=$!
    for ((idx=0; idx<180; idx++)); do
        if [[ -e $pref && $(cat "$pref") == acm+ncm ]] && grep -Fq 'video=Composite-1:NTSC' /boot/armbianEnv.txt &&
           grep -Eq '/api/interfaces/cvbs[?]qa=complete HTTP/[0-9.]+" 200' result/chromium-server.log; then break; fi
        kill -0 "$server" || { cat result/chromium-server.log; return 1; }
        sleep 1
    done
    kill "$server" || :
    wait "$server" || :
    [[ $idx -lt 180 ]] || { cat result/chromium-server.log; return 1; }
}
