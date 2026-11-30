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
    # Browser management is separate from the virtual USB controller being reconfigured.
    local idx
    echo 'nobody ALL=(root) NOPASSWD: /opt/armbian-config-zero2w/bin/opi-board-io' >/etc/sudoers.d/opi-web-qa
    chmod 440 /etc/sudoers.d/opi-web-qa
    export OPI_WEB_TOKEN=$(cat input/viewer) OPI_WEB_OPERATOR_TOKEN=$(cat input/operator)
    runuser -u nobody -- /usr/bin/opi-board-web --host 127.0.0.1 --port 5000 >result/chromium-server.log 2>&1 &
    local server=$!
    python3 input/serial-http.py guest >result/web-relay.log 2>&1 &
    local relay=$!
    for ((idx=0; idx<360; idx++)); do
        if [[ -e $pref && $(cat "$pref") == acm+ncm ]] && grep -Fq 'video=Composite-1:NTSC' /boot/armbianEnv.txt &&
           grep -Eq '/api/interfaces/cvbs[?]qa=complete HTTP/[0-9.]+" 200' result/chromium-server.log; then break; fi
        kill -0 "$server" "$relay" || { cat result/{chromium-server,web-relay}.log; return 1; }
        sleep 1
    done
    kill "$server" "$relay" || :
    wait "$server" || :
    [[ $idx -lt 360 ]] || { cat result/chromium-server.log; return 1; }
}
