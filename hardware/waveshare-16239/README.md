# Waveshare 4.3inch DSI LCD on Orange Pi Zero 3W

This profile targets **SKU 16239**, the 800×480 Raspberry Pi DSI model, on the
Armbian 6.6.98 vendor kernel. In **Шины и контакты → MIPI LCD**, preview
the Waveshare profile, save and reboot. The same menu can disable it. The
displayed status describes the loaded or pending DT. An upgrade keeps the
selection. Removing the companion package deselects its overlay for the next
boot under the BUS002 boot lock. Other overlays and bus speeds are preserved.

The board has a 30-pin FPC LCD connector. Waveshare supplies a Raspberry Pi
15-pin ribbon for this display. Physical testing requires a verified adapter
for DSI1 clock and data lane 0, grounds, TWI12 clock/data and the panel's
power requirements. The kit has not been electrically qualified on the Zero
3W. The board schematic identifies TWI12 clock/data on LCD pins 23/24.
These are connector-local numbers, independent of the 40-pin header.
[Zero 3W schematic, sheet 17](https://drive.google.com/file/d/1LWNa-VwCVXKQ4rQheLolr_EWw8pe3zkn/view) · [Waveshare SKU 16239](https://www.waveshare.com/4.3inch-dsi-lcd.htm)

Waveshare specifies the Raspberry Pi seven-inch KMS protocol for this SKU.
The Zero 3W overlay uses the BSP TCON1, DSI1, combo PHY and virtual panel.
The bridge uses one RGB888 data lane and TC358762 generic-write initialization.
The I²C MCU at 0x45 controls the bridge reset, regulator and Linux backlight.
The touch controller at 0x38 uses the Raspberry Pi EDT driver with input-core
polling for the IRQ-less cable. Native timing is 800×480 at nominal 60 Hz.
The vendor Goodix device at 0x14 is disabled while the profile is active.
I²C2, I²C3 and header PWM are independent of this connector.
[Waveshare setup](https://www.waveshare.com/wiki/4.3inch_DSI_LCD) · [Reference overlay](https://github.com/raspberrypi/linux/blob/bba53a117a4a5c29da892962332ff1605990e17a/arch/arm/boot/dts/overlays/vc4-kms-dsi-7inch-overlay.dts) · [TC358762 driver](https://github.com/orangepi-xunlong/linux-orangepi/blob/2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f/drivers/gpu/drm/bridge/tc358762.c) · [BSP panel driver](https://github.com/orangepi-xunlong/linux-orangepi/blob/2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f/bsp/drivers/drm/panel/panel-dsi.c)

## Build the companion package

Use the prepared ARM64 headers for the 26.11.3 vendor kernel (also used by
the project's PWM kernel). Put these two upstream C files in a source directory
using the indicated basenames. The builder verifies their SHA-256 hashes and
includes the sources and polling patch with the binaries.
[rpi-panel-attiny-regulator.c](https://raw.githubusercontent.com/orangepi-xunlong/linux-orangepi/2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f/drivers/regulator/rpi-panel-attiny-regulator.c) · [edt-ft5x06.c](https://raw.githubusercontent.com/raspberrypi/linux/bba53a117a4a5c29da892962332ff1605990e17a/drivers/input/touchscreen/edt-ft5x06.c)

```sh
CROSS_COMPILE=aarch64-linux-gnu- ./build-package.sh "$KERNEL_HEADERS" "$SOURCE_DIR" "$OUTPUT_DIR" "$TARGET_BOOT_CONFIG"
```

Use the target image's `/boot/config-6.6.98-vendor-sun60iw2` as the last
argument. For a cross-build, prepare host kbuild tools separately and keep
the original generated configuration from the matching ARM64 headers.
The builder checks enabled options against the target before and after kbuild.

Install the resulting ARM64 package alongside the configurator. It installs the
DTBO and modules for that kernel release and updates the module index. Selecting
the profile is a separate action. On the physical rig verify cold boot, image
stability, brightness through Linux backlight, touch coordinates at all four
corners, and recovery after blanking or suspend.

Run `tests/hardware/waveshare-16239-modules/run.sh KERNEL_IMAGE MODULE_DIRECTORY`
to load and unload both packaged modules in a 384 MiB offline QEMU guest.
Set `QEMU` to the qemu-system-aarch64 executable when it is outside PATH.

The [clean Trixie acceptance record](../../tests/hardware/evidence/zero3w-waveshare-kit-2026-11-29.json)
covers an offline upgrade from revision -2 to -3, removal with the profile
selected, reinstall, purge and a stock-kernel boot. Both packaged drivers bound
to the virtual TWI12 clients. Linux backlight writes reached the modeled MCU PWM
register and evdev reported press, movement and release in separate frames.
