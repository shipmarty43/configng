# PWM002 kernel image packages

The upgrade replaces the board's standard Armbian `linux-image` package. The Debian version gains the suffix `+pwm002.1`. Keeping the release reported by `uname -r` lets Armbian use the existing device-tree package and boot hooks. The image, System.map, kernel config and loadable modules are rebuilt together. On Zero 3W the module inventory includes the out-of-tree PowerVR driver.

The rollback package contains the stock OCI payload and the installed Debian version from the clean board image. Armbian uses different version strings for the OCI artifact and the distribution package. Match the installed package's `Armbian-Original-Hash` when selecting the OCI artifact and compare its maintainer scripts with those in the clean image. The packaging tool verifies the payload against the clean image's dpkg MD5 manifest before building either package.

## Using a matched kit

Select the directory for the board and distribution kernel version. From that board directory, install the single file in `current/` with `sudo dpkg -i ./current/linux-image-*.deb` and reboot. Check the Debian version with `dpkg-query -W linux-image-current-sunxi64` on Zero 2W or `dpkg-query -W linux-image-vendor-sun60iw2` on Zero 3W. PWM002 checks the parameters parsed by the booted driver when starting a live operation.

To restore the original kernel, install the single file in `rollback/` with `sudo dpkg -i ./rollback/linux-image-*.deb` and reboot. PWM boot selections belong to the configurator. Use its saved-change rollback to restore a previous overlay selection as needed.

## Building

Use the kernel source revision, Armbian framework revision and board config from the target image. Apply the board's PWM patch after its Armbian patch set. Build with `ARCH=arm64`, an AArch64 cross toolchain and the stock release suffix. Build `Image modules` and install to a staging directory with `INSTALL_MOD_PATH` and `INSTALL_MOD_STRIP=1`. Run the distribution family's extra-module build hook when applicable. On Zero 3W this installs `extra/pvrsrvkm.ko`.

With a prepared kernel build and a complete module staging directory, run

```sh
python3 packaging/pwm-kernels/package.py "$OCI_IMAGE_DEB" "$INSTALLED_DEB_VERSION" \
    "$INSTALLED_MD5SUMS" "$KIT/rollback"
python3 packaging/pwm-kernels/package.py "$OCI_IMAGE_DEB" "$INSTALLED_DEB_VERSION" \
    "$INSTALLED_MD5SUMS" "$KIT/current" --build "$KBUILD_OUTPUT" --modroot "$MODULE_STAGE"
```

The builder requires the correct ARM64 Image magic, kernel release, built-in PWM symbol, module inventory and module dependency resolution. It keeps the selected board DTBs and the original Armbian maintainer scripts. Verify a distributed kit with `sha256sum -c SHA256SUMS` from its root.

## Testing installation and rollback

The runner requires a regular raw board image, an ARM64 static BusyBox, qemu-system-aarch64, qemu-img, cpio, e2fsprogs and dpkg-deb. It creates a fresh qcow2 layer and two small virtual disks in the new work directory. The VM has no networking or host directory export.

```sh
bash tests/packaging/pwm-kernels/check-image.sh orangepizero2w "$CLEAN_2W_IMG" \
    "$STOCK_2W_DEB" "$PWM_2W_DEB" "$ARM64_BUSYBOX" "$NEW_2W_WORKDIR"
bash tests/packaging/pwm-kernels/build-virt-ecam.sh "$VENDOR_6_6_98_SOURCE" \
    "$HOST_PREPARED_VENDOR_HEADERS" "$NEW_FIXTURE_DIR"
bash tests/packaging/pwm-kernels/check-image.sh orangepizero3w "$CLEAN_3W_IMG" \
    "$STOCK_3W_DEB" "$PWM_3W_DEB" "$ARM64_BUSYBOX" "$NEW_3W_WORKDIR" "$NEW_FIXTURE_DIR/qa-ecam.ko"
```

The Zero 3W board kernel omits QEMU virt's ECAM host. Its test initramfs loads that transport from the vendor PCI sources so the stock and patched kernels can access their virtual USB disks. It lives only in the runner's initramfs. Guest logs return on a separate ext4 disk, which also works with the vendor kernel's limited console drivers.

The guest runs the real dpkg and boot hooks on the board root filesystem. The runner boots the stock kernel, installs the upgrade, boots the exact Image copied from the upgraded guest, reinstalls the stock version, and boots the Image copied back after rollback. It loads and unloads the packaged pwm-fan module and checks the PWM symbol in the running kernel, package version, control sums for each module, selected boot Image, U-Boot ramdisk header and payload, board DTB and boot environment. QEMU supplies the early initramfs. Target boot ROM, U-Boot execution, physical PWM and fan behaviour require their respective boards.

## Acceptance on 28 November 2026

| Board | Clean image | Upgrade under dpkg | Restored version | Loadable modules |
|---|---|---|---|---:|
| Zero 2W | Armbian community Resolute XFCE, 6.18.57-current-sunxi64 | `26.11.0-trunk.108+pwm002.1` | `26.11.0-trunk.108` | 2680 |
| Zero 3W | Armbian Trixie Minimal, 6.6.98-vendor-sun60iw2 | `26.11.3+pwm002.1` | `26.11.3` | 465 |

Both boards completed three cold boots of their own kernels under QEMU. With systemd running on each board's original root filesystem, dpkg installed the upgrade and later downgraded to the original version. The second boot detected the patched driver's symbol, and the third boot restored the stock Image byte for byte. All module files matched their package manifest, `pwm-fan` loaded and unloaded on each boot, and the two source images kept their original SHA-256. The board DTB, boot script and environment passed the same checksum checks before and after each package change. The regenerated U-Boot ramdisk matched the initramfs and passed its header and data CRC checks. The local kit contains the guest logs for each phase. [Package, board and boot Image hashes](../../tests/hardware/evidence/pwm-kernels-2026-11-28.json)

The build used the configs from the images, GCC 14.3, binutils 2.46 and pahole 1.31 with BTF enabled. Temporary DWARF sections were compressed on disk. The Zero 2W build used the 6.18.57 stable kernel, the board distribution's kernel-code patches and its enabled extra drivers, including UWE5622. The Zero 3W build applied the distribution patch set to the pinned Orange Pi kernel and rebuilt the separate PowerVR module. Both packages retained the board DTBs supplied by their original Armbian artifacts. [Zero 2W framework revision](https://github.com/armbian/build/tree/fac57a02f1c6ff2221a3f3099a1094dcdf41be26) · [Zero 3W framework revision](https://github.com/armbian/build/tree/0bf4c8e96) · [A733 vendor kernel](https://github.com/orangepi-xunlong/linux-orangepi/tree/2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f)

Both distribution DTBs also passed the PWM002 profile and rollback checks. The register double passed on the selected driver inputs. It checked complementary output shutdown, fan-channel preservation and A733 capture, error cleanup and counted bursts. QEMU executed the package-selected Image with a test initramfs. These runs cover packaging, boot selection and the Linux userspace lifecycle. Electrical timing and the board's U-Boot execution remain physical acceptance items.

## Matched header configurator kits

The full kit has a configurator and WiringPi C/Python package in `support/`,
the ABI-matched GPIO preset and I²C recovery modules, and the PWM kernel and
rollback in `current/` and `rollback/`. Zero 2W also includes its DFR0528 driver.
Build the configurator with `packaging/zero2w/build.py REVISION --core-only --output OUT --work WORK`.
Build the WiringPi package in the corresponding WiringPi fork. The Zero 3W Trixie
image requires a library built against an appropriate Debian sysroot.

```sh
python3 packaging/pwm-kernels/assemble-kit.py "$KERNEL_KIT" "$CORE_DEB" "$GPIO_DEB"     "$NEW_KIT" "$I2C_RECOVERY_KO" "$DFR0528_KO" --wiringpi "$WIRINGPI_DEB"
```

Use DFR0528 and recovery modules built for the selected board kernel ABI. The assembler
checks module names and vermagic, pairs the kernel with its original version,
and emits the checksum manifest. The complete kit installs with
`sudo ./apply.sh install`. Use PWM002 to undo the saved profile and
`sudo ./apply.sh rollback-kernel` to restore the original kernel. Support
packages stay installed. The installer checks board identity, the installed
kernel package version and the kit checksums.

Set `PWM_CONFIG_KIT` when running the image lifecycle test to exercise the
real packaged PWM002 menu under a PTY. `PWM_QA_I2C` adds the memory-backed
test adapter from `tests/packaging/header-kit/qa_i2c.c`. On Zero 3W,
`PWM_QA_GPIO` additionally supplies `qa_gpio.c` built as a module. They
belong on the test input disk only. The reboot check compares every boot
assignment and comment and the contents of the PWM overlays. Armbian may
reappend the usbstoragequirks assignment during boot. The test preserves that
distinction while checking the selected profile, the fan levels and rollback.

### Zero 3W offline kit with Waveshare 16239

Pass `--waveshare /path/to/opi-zero3w-waveshare-16239_*_arm64.deb` (a single
resolved file) to `assemble-kit.py` to put the companion in `support/`. Archive
the resulting board directory. On the board, check its `SHA256SUMS` and run
`sudo ./apply.sh install` from that directory. Selecting MIPI LCD in BUS002 is
a separate boot setting. The kit also contains the original kernel for
`./apply.sh rollback-kernel`.

For the clean-image acceptance run, extract that archive and set
`PWM_CONFIG_KIT` to the extracted board directory. Set `WS_QA_PREVIOUS` to
the previously released companion DEB and `WS_QA_ADAPTER` to the RAM-only
adapter built below. Then use the Zero 3W `check-image.sh` invocation above.
This mode uses the existing ECAM test module and static ARM64 BusyBox.
It exercises a fresh install, selected package upgrade, active removal,
reinstall, purge and a final stock boot with the LCD disabled.

```sh
mkdir "$QA_BUILD"
cp tests/hardware/waveshare-16239-modules/qa_ws_i2c.c "$QA_BUILD/"
echo 'obj-m := qa_ws_i2c.o' > "$QA_BUILD/Makefile"
make -j2 -C "$KERNEL_HEADERS" ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- M="$QA_BUILD" modules
export WS_QA_ADAPTER="$QA_BUILD/qa_ws_i2c.ko"
```

Only the guest receives that adapter. In the selected boot the harness applies
the shipped DTBO to QEMU fixup targets and exposes its two real TWI12 child
descriptions to the Linux I²C core. The adapter models the ATtiny register
file and the touch controller's reports. The userspace test writes to Linux
backlight, observes register 0x86 and counter changes, and reads press, move
and release frames from the bound touchscreen's evdev node. The DSI panel
itself stays disabled on virt. Physical light output, touch calibration and
display timing require the panel and adapter.

### Zero 2W Resolute kit with USB0 cold-boot acceptance

Use the released Zero 2W USB0 configurator DEB as the configurator argument to
`assemble-kit.py`, together with the board's matched stock/PWM kernel pair, GPIO
and WiringPi packages, and its I²C recovery and DFR0528 modules. Archive the
resulting board directory and extract that archive before starting the tests.

For this test the QEMU-only dummy_hcd module has two UDCs. Its second UDC has
the USB0 OF node and a platform parent named `5100000.usb`, as on sunxi.
The test initramfs loads it before switching to the distribution's systemd.
Only the published kit is installed in the guest. The fixture is never part
of the installable kit.

```sh
tests/hardware/usb0-gadget/build-dummy.sh "$KERNEL_SOURCE" "$PREPARED_ARM64_HEADERS" "$NEW_DUMMY_DIR"
export USB0_QA_DUMMY="$NEW_DUMMY_DIR/dummy_hcd.ko"
export PWM_CONFIG_KIT="$EXTRACTED_NEW_KIT/zero2w"
unset USB0_QA_PREVIOUS_KIT
bash tests/packaging/pwm-kernels/check-image.sh orangepizero2w "$CLEAN_RESOLUTE_IMG" \
    "$PWM_CONFIG_KIT"/rollback/*.deb "$PWM_CONFIG_KIT"/current/*.deb "$ARM64_BUSYBOX" "$NEW_FRESH_WORKDIR"
export USB0_QA_PREVIOUS_KIT="$EXTRACTED_PREVIOUS_KIT/zero2w"
bash tests/packaging/pwm-kernels/check-image.sh orangepizero2w "$CLEAN_RESOLUTE_IMG" \
    "$PWM_CONFIG_KIT"/rollback/*.deb "$PWM_CONFIG_KIT"/current/*.deb "$ARM64_BUSYBOX" "$NEW_UPGRADE_WORKDIR"
```

Each invocation uses its own qcow2 layer and four cold boots. Boot the
installed PWM kernel before loading its USB modules: stock and PWM share a
release string but have different builds. After selecting ACM + NCM once, the
next two QEMU processes start with fresh RAM and the same guest root disk.
A passive test rule records the UDC add properties before a subsequent bind
changes the udev database. The guest checks these and PID 1's start/success
journal records for the current boot ID,
the bound interfaces, stable USB identity and two-way host traffic. It uses
the installed kernel rollback command and verifies the byte-identical restored
Image, package versions and dpkg audit.

## Combined H618 PWM and CVBS release

For Zero 2W the combined image keeps the distribution kernel ABI. Start with
the Armbian source and external module recipe used for PWM002 on the target
Resolute image. Apply the H616 PWM patch and the patch emitted by
`hardware/cvbs/kernel-patch.sh` to the release-matched sunxi tree. The DE33
hunk applies to both the diagnostic kernel series and the later Armbian
series that also supports the v35x RCQ mixer. Use the image's full config,
build the Image and every module, then install the stripped modules into a
private staging directory. Keep the previous stock rollback package.

```sh
python3 hardware/cvbs/tests/check-dtb.py "$STOCK_DTB" "$KERNEL" --output "$DT_OUT"
python3 packaging/pwm-kernels/package.py "$OCI_IMAGE_DEB" 26.11.0-trunk.108 \
    "$IMAGE_DPKG_MD5" "$KERNEL_KIT/current" --build "$KBUILD_OUT" --modroot "$MODULE_ROOT" \
    --revision 3 --cvbs-overlay "$DT_OUT/zero2w-cvbs.dtbo"
```

The package adds the user overlay, a SHA-256 manifest for the paired Image and
overlay, and a prerm hook for leaving a CVBS-capable kernel. The previous
`+pwm002.1` package on Zero 2W can upgrade through the combined kit.
The dashboard package is built by the armbian-gui fork's
`packaging/web-package.py COMMIT OUT`. Pass it to `assemble-kit.py` with
`--dashboard WEB.deb` and one `--web-dep PACKAGE.deb` per missing signed
distribution dependency, resolved against the clean guest's dpkg status.
Both kits can use the same Trixie-compatible ARM64 WiringPi package.
Preserve the original licenses of all three projects.

For the combined Resolute lifecycle use the normal USB0 kernel harness with
`USB0_QA_DUMMY`, `PWM_CONFIG_KIT`, and `CVBS_QA_DRM` pointing to the
QEMU-only test module built from `tests/packaging/board-release/qa_composite.c`.
An optional `CVBS_QA_BROWSER_PORT` (free high localhost port) runs Chromium
against the guest's installed loopback dashboard through a dedicated virtual
PCI UART and a private Unix socket. The guest has no network card. The browser
credentials, temporary sudoers entry and
virtual KMS driver exist only in the disposable fixture. The driver uses real
DRM TV property helpers and reads the saved standard from the boot arguments.
