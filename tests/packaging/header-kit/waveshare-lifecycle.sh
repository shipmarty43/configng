# Sourced by the disposable Trixie guest; working directory is /run/qa.
lcd_pkg=opi-zero3w-waveshare-16239
broker=/opt/armbian-config-zero2w/bin/opi-bus-profile
olddeb=input/waveshare-previous.deb
candidates=(input/kit/support/opi-zero3w-waveshare-16239_*.deb)
[[ ${#candidates[@]} == 1 ]]
newdeb=${candidates[0]}
oldver=$(dpkg-deb -f "$olddeb" Version)
newver=$(dpkg-deb -f "$newdeb" Version)
dtbo=/boot/dtb/allwinner/overlay/sun60i-a733-waveshare-16239.dtbo
krdir=/lib/modules/$rel/updates/waveshare-16239

installed_lcd() {
    [[ $(dpkg-query -W -f='${db:Status-Status} ${Version}' "$lcd_pkg") == "installed $1" ]]
    [[ -f $dtbo && -f $krdir/edt-ft5x06.ko && -f $krdir/rpi-panel-attiny-regulator.ko ]]
}
select_route() {
    local token
    "$broker" preview "$1" > result/preview.json
    token=$(jq -er '.token | strings' result/preview.json) || { cat result/preview.json; return 1; }
    "$broker" apply "$1" "$token"
}
check_rates() {
    grep -Fx 'opi_a733_i2c2_saved_hz=100000' /boot/armbianEnv.txt
    grep -Fx 'opi_a733_i2c3_saved_hz=400000' /boot/armbianEnv.txt
}
check_absent() {
    [[ ! -e $dtbo && ! -e $krdir/edt-ft5x06.ko && ! -e $krdir/rpi-panel-attiny-regulator.ko ]]
    if modinfo edt_ft5x06 >/dev/null 2>&1 || modinfo rpi_panel_attiny_regulator >/dev/null 2>&1; then return 1; fi
}
if [[ $phase == install ]]; then
    . /etc/os-release
    [[ $VERSION_CODENAME == trixie && $(dpkg --print-architecture) == arm64 ]]
    [[ ! -e $dtbo && ! -e $broker ]]
    dpkg --compare-versions "$newver" gt "$oldver"
    verify_pkg "$original" "$stocksha"
    # Fresh install on the stock kernel, then test the published predecessor on the same COW image.
    dpkg -i "$newdeb"; installed_lcd "$newver"
    dpkg -r "$lcd_pkg"; check_absent
    dpkg -i input/kit/support/armbian-config-zero2w_*.deb "$olddeb"
    installed_lcd "$oldver"
    select_route a733-i2c2-100000
    select_route a733-i2c3-400000
    select_route a733-spi3-on+camera+i2c2+i2c3
    check_rates
    cp /boot/armbianEnv.txt result/without-lcd.env
    select_route a733-lcd-on
    cp /boot/armbianEnv.txt result/with-lcd.env
    # The kit includes the candidate kernel, so Armbian may reorder unrelated boot assignments.
    bash input/kit/apply.sh install
    verify_pkg "$updated" "$patchedsha"
    installed_lcd "$newver"
    kit_compare_env result/with-lcd.env
    cp /boot/Image result/installed.Image
    echo "PASS clean Trixie fresh install/remove $newver and selected upgrade $oldver -> $newver through offline kit"
elif [[ $phase == downgrade ]]; then
    verify_pkg "$updated" "$patchedsha"; installed_lcd "$newver"
    kit_compare_env result/with-lcd.env; check_rates
    grep -Eq '^overlays=(.*[[:space:]])?(sun60i-a733-)?waveshare-16239([[:space:]]|$)' /boot/armbianEnv.txt
    (cd /boot/dtb/allwinner/overlay && sha256sum -c /run/qa/input/lcd-dtbo.sha256)
    insmod input/qa_ws_i2c.ko
    modprobe rpi_panel_attiny_regulator; modprobe edt_ft5x06
    python3 input/check-input.py
    dpkg -r "$lcd_pkg"; check_absent
    kit_compare_env result/without-lcd.env; check_rates
    "$broker" state > result/after-removal.json
    jq -e '.current.mipi_lcd=="Выключен" and .current.i2c_clocks.twi2.hz==100000 and .current.i2c_clocks.twi3.hz==400000' result/after-removal.json
    if "$broker" preview a733-lcd-on >result/missing-panel.log 2>&1; then exit 1; fi
    grep -F "$lcd_pkg" result/missing-panel.log
    dpkg --purge "$lcd_pkg"; check_absent
    # Reinstallation must not silently arm the panel for the next boot.
    dpkg -i "$newdeb"; installed_lcd "$newver"; kit_compare_env result/without-lcd.env
    dpkg --purge "$lcd_pkg"; check_absent
    bash input/kit/apply.sh rollback-kernel
    verify_pkg "$original" "$stocksha"
    cp /boot/Image result/restored.Image
    echo "PASS active removal, independent clocks, working panel state, purge and reinstall"
elif [[ $phase == restored ]]; then
    verify_pkg "$original" "$stocksha"; check_absent; check_rates
    kit_compare_env result/without-lcd.env
    [[ ! -e /sys/module/edt_ft5x06 && ! -e /sys/module/rpi_panel_attiny_regulator ]]
    test -z "$(dpkg --audit)"
    echo "PASS restored stock boot without LCD, stable SPI3 clocks and clean dpkg database"
else
    exit 2
fi
