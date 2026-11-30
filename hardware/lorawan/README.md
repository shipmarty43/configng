# Zero 2W LoRaWAN Class A node

Software implementation for the Waveshare **SPI SX1262 433 MHz/GNSS HAT**,
Orange Pi Zero 2W and the H618 WiringPi fork. **Not yet tested on the board or
against a gateway.** The offline Class A acceptance test exercises the end-device service loop against a separate test server.

## Implemented contract

- EU433, LoRaWAN 1.0.4 **OTAA, Class A**, using RadioLib's MAC, crypto, ADR,
  duty-cycle controls and RX1/RX2 implementation. No replacement packet format.
- Separate native `opi-lorawan` process and optional systemd unit. Configuration
  and credentials are separate private files; keys never enter command arguments.
- Periodic fixed 1–32-byte payload, FPort 1–223, optional confirmed uplinks;
  received payloads and return codes go to the journal. GPS/battery telemetry
  encoders and automatic downlink command execution are not part of v0.1.
- Persistent nonces and session, identity binding, atomic replacement and fsync,
  state lock, write-ahead reservation and conservative crash recovery.
- `armbian-config` menu/API for checking, status, start and stop. Installation,
  provisioning and hardware verification are separate explicit steps. No boot
  overlays or automatic service enablement are changed by this component.

Class B/C, ABP, LoRaWAN 1.1, other bands, ChirpStack installation and a generic
Python GPIO package are not implemented here. The native HAL already reuses the
validated WiringPi GPIO mapping; this does not complete the Python binding work.

## Dependencies and build

The application is GPL-3.0-or-later. RadioLib is used as an external dependency,
not copied into the configurator. Its MIT license and WiringPi's LGPL license
remain applicable when distributing binaries/libraries.

Use [RadioLib revision 3b1d917](https://github.com/jgromes/RadioLib/tree/3b1d917bbacba0062dd7064c1157893ef9c6384e)
and [WiringPi H618 revision 3994de5](https://github.com/shipmarty43/WiringPi/tree/3994de57b25201da906372abb51d063afc9dc9ea).
The build rejects a different or dirty RadioLib tree because nonce
reservation depends on its protected state layout. There are no build-time
downloads. Use a C++20 compiler, CMake, Git, OpenSSL development headers, and
Python 3.10+ with `cryptography` for the test server (`python3-cryptography` on Debian/Ubuntu). On Debian/Ubuntu the general build prerequisites are
`build-essential cmake git libssl-dev python3`; build/install the specified
WiringPi fork separately and run its installation's library-cache update.

```sh
git clone https://github.com/jgromes/RadioLib.git /path/to/RadioLib
git -C /path/to/RadioLib checkout 3b1d917bbacba0062dd7064c1157893ef9c6384e
cmake -S hardware/lorawan -B /tmp/opi-lorawan-build \
  -DRADIOLIB_SOURCE_DIR=/path/to/RadioLib
cmake --build /tmp/opi-lorawan-build -j2
ctest --test-dir /tmp/opi-lorawan-build --output-on-failure
sudo cmake --install /tmp/opi-lorawan-build
sudo systemd-tmpfiles --create /usr/local/lib/tmpfiles.d/opi-radio.conf
sudo systemctl daemon-reload
```

Default install prefix is `/usr/local`, matching the provided unit. For a
development library outside the system paths, provide `WIRINGPI_INCLUDE_DIR`
and `WIRINGPI_LIBRARY`. Build on AArch64 for deployment; a host x86 binary is
only a host-test artifact. Do not run `systemctl enable` during installation.

## Configuration and fresh identity provisioning

```sh
sudo install -d -m 700 /etc/opi-lorawan /var/lib/opi-lorawan
sudo install -m 600 hardware/lorawan/lorawan.conf.example /etc/opi-lorawan/lorawan.conf
sudo install -m 600 hardware/lorawan/credentials.conf.example /etc/opi-lorawan/credentials.conf
```

Edit the two files locally. The credential placeholders deliberately fail
validation. Register a **fresh** device identity on the network server, select
LoRaWAN 1.0.4 / EU433, and enter JoinEUI, DevEUI and AppKey. EUIs are 16 hex
digits in displayed MSB-first order; AppKey is 32 hex digits. No byte reversal,
spaces or `0x` prefixes. Never commit the populated files.

The configuration parser accepts exactly the documented keys, no shell
expansion or sourced script. Both files must be owned by the executing user
with no group/other permissions. Production uses root; test fixtures use the
test user. The example leaves `enabled=false` and `wiring_verified=false`.

```sh
sudo opi-lorawan check /etc/opi-lorawan/lorawan.conf \
  /etc/opi-lorawan/credentials.conf /var/lib/opi-lorawan
sudo opi-lorawan provision /etc/opi-lorawan/lorawan.conf \
  /etc/opi-lorawan/credentials.conf /var/lib/opi-lorawan
```

`check` and `provision` do not open GPIO/SPI. Provisioning refuses an existing
state file, including a corrupt one. Missing/corrupt/incompatible state during
normal operation causes a hard failure, never automatic zero counters. If an
identity has already transmitted from another installation, do not provision it
as fresh here. Preserve its newest state or register a new identity. Restoring
an old SD backup with the same identity can roll back counters; the file checksum
cannot detect such a valid old copy. No counter-reset command is provided.

## Hardware activation gate

The fixed physical map is CS **40**, DIO1 **36**, RESET **12**, BUSY **38**,
TX/antenna switch **31**, SPI MOSI/MISO/CLK **19/21/23**. See the
[standard shield profile and source](../../tests/hardware/zero2w-radio-ecosystem.md).
The user confirmed direct 40-pin shield mounting. Kernel routing and resource
ownership still require verification before enabling it. The HAL requires both
Zero 2W and H618 DT compatibles and checks WiringPi's physical-to-SoC map.

The example uses `spidev=auto` to discover the live SPI1 radio. An explicit
`/dev/spidevBUS.0` also works. Before any transfer the HAL verifies the opened
character device, its live DT controller and peripheral, active-low CS on PI3,
PH6/PH7/PH8 pinmux and exclusive CS0 assignment. The kernel controls NSS for
each complete RadioLib frame, including its wake-up NOP. The GPIO ABI v1
claims BUSY, DIO1, reset and the RF switch before reset. Physical 31 is LOW
in TX and idle, HIGH in RX. The radio reads the shared SX1262 SPI clock at startup (2 MHz by default, up to the live DT ceiling or 16 MHz, whichever is lower), with SPI mode 0, an 8-bit word,
a crystal and DIO2 switch control.

Build and install the canonical [HAT overlay](https://github.com/shipmarty43/armbian-gui/blob/7b052bb6820744614e3f1579caa6e893c01986cf/hardware/overlays/opi-zero2w-sx1262.dts)
as `/boot/overlay-user/opi-zero2w-sx1262.dtbo` using `dtc -@ -I dts -O dtb`.
In System → Hardware → Device Tree Overlays choose Waveshare SX1262, or use
`armbian-config --api module_devicetree_overlays sx1262 enable`. Status shows
the next-boot selection, bound endpoint and backup IDs. Disable removes the HAT
token. To revert one change, pass `sx1262 rollback change.ID`. The manager
checks the current environment against that change before restoring its saved
copy. Apply the boot selection on the next reboot.

Only after checking these assumptions and arranging a matching gateway should
both activation flags become true. Then use **System → Hardware → LoRaWAN node**
in the fork, or:

```sh
sudo armbian-config --api module_lorawan check
sudo armbian-config --api module_lorawan start
sudo armbian-config --api module_lorawan status
sudo journalctl -u opi-lorawan -f
sudo armbian-config --api module_lorawan stop
```

Use `armbian-config-zero2w` instead when using the isolated fork wrapper on the
test board. The menu appears only when `/usr/local/bin/opi-lorawan` is installed.
Start refuses an active known radio service rather than stopping it implicitly.
The unit also declares conflicts and the process holds `/run/lock/opi-radio.lock`.
The armbian-gui Python driver acquires the same lock before opening hardware.
Inspect the current holder using `armbian-config --api module_lorawan owner`.
Future Meshtastic/Reticulum launchers must participate in the same lock. Unmanaged
programs are not controlled by a cooperative lock; GPIO ownership still applies.
Reticulum on LAN can remain active while LoRaWAN owns the HAT.

## Persistence and timing

Before a join, the **next** DevNonce is committed to disk while RadioLib uses
the reserved current value. A failure consumes that nonce; exhaustion stops the
service instead of wrapping. Before any uplink, the durable session is removed
while its nonces remain. After a successful exchange, current counters, keys and
MAC state are saved together with their integrity digest. A crash in between
therefore forces a new OTAA session rather than reusing an uncertain frame count.
An ambiguous radio error also drops the live session before retrying.

The service requires a plausible wall clock, preserves a next-operation time
across boots, and writes a one-hour conservative holdoff before an exchange.
After success it uses the greater of the configured interval and RadioLib's
duty-cycle delay; after failure/interruption the holdoff remains conservative.
A backwards clock step extends the wait. A correct system clock is still an
operational prerequisite; the plausibility check is not proof of synchronization.

GPIO events are polled and callbacks dispatched on the same thread at yield
points, avoiding concurrent access to RadioLib's callback flags. Linux scheduling
and RX-window timing must be measured on the real board under load. This is not
a hard real-time guarantee. SIGTERM interrupts waits; unfinished exchanges keep
the conservative recovery record. Stop attempts standby and releases owned pins.

## Validation and remaining acceptance

The persistence unit tests exercise real RadioLib serialization with synthetic
state, failed restore, nonce exhaustion,
identity mismatch, file integrity, exclusive state ownership, atomic replacement,
child-process exit, permissions and symlink rejection. CLI tests cover checking,
provisioning, disabled-run refusal and rejection of existing/corrupt state.
HAL tests use link-time GPIO doubles for restricted pin access, request/read/write
failures, edge dispatch, cancellation and per-line cleanup; they do not exercise
kernel ioctls or physical timing.
The Bats tests in `tests/bats/lorawan.bats` check configurator service dispatch
and conflict refusal using mocks. A running service does not prove connectivity.

### Full no-radio Class A session

```sh
ctest --test-dir /tmp/opi-lorawan-build -V -R '^class-a-session$'
```

The production CLI provisions a fresh private identity state and checks its
saved session. The test node runs the same SX1262 startup, RadioLib MAC,
nonce reservation, session restore and durable exchange loop as the service.
A test-only HAL exchanges virtual SPI bytes, DIO1 interrupts and clock ticks
with a RAM-backed transceiver. The Python test server runs outside the node
process. It validates JoinEUI, DevEUI and MIC, derives its own NwkSKey and
AppSKey from the OTAA request, verifies/decrypts each ConfirmedDataUp and
constructs authenticated, encrypted application downlinks. Only pipes carry
frames. The fixture generates temporary test credentials and requires no gateway or radio hardware.

Two fresh sessions exercise JoinAccept in RX1 and RX2. Each uses 1000/2000 ms
data windows and 5000/6000 ms join windows. The server schedules from the end
of the uplink; the modeled receiver must be listening at the scheduled instant
on the matching frequency, SF and bandwidth. Tests check RxTimeout in an empty
RX1 before a scheduled RX2 delivery. Three acknowledged application uplinks
are followed by a fourth receiving valid application data with the ACK bit
clear. The service must report both the received payload and its actual ACK
status. Delays are virtual and do not measure Linux scheduling on a board.

After the first two data exchanges the node process exits, leaving the
server's session alive. A new node process loads the same store and verifies
the address, next DevNonce and both traffic counters. The server independently
checks the next on-wire FCntUp and the node decrypts its next FCntDown.
[Test server](tests/class_a_server.py) · [LoRaWAN L2 1.0.4](https://resources.lora-alliance.org/getting-started-with-lorawan/ts001-1-0-4-lorawan-l2-1-0-4-specification) · [EU433 regional parameters](https://read.uberflip.com/i/1540208-rp002-1-0-5-lorawan-regional-parameters/24) · [Acceptance record](../../tests/hardware/evidence/zero2w-lorawan-class-a-2026-11-29.txt)

Still required on hardware: SPI/reset/BUSY/IRQ/RF-switch verification, OTAA join
against a real EU433 gateway/server, RX1/RX2 and confirmed acknowledgments,
ADR/channel changes, restart/power-loss tests and long-packet reliability. The
previously documented Waveshare long-message concern has not been
diagnosed or fixed by this code. No LoRaWAN certification is claimed.

The [2026-10-27 host validation record](../../tests/hardware/zero2w-lorawan-software-2026-10-27.md)
records exact dependencies and checks for this software checkpoint.

See the [radio and GNSS offline acceptance record](../../tests/hardware/zero2w-sx1262-gnss-offline.md) for the updated HAL, overlay and process-ownership checks.

The Class A test also drops a downlink in both receive windows. It kills the
node after the server authenticates the next uplink and again during the next
OTAA exchange, before the client can commit the reply. The server validates
DevNonce 0, 1 and 2 and the sequence of (session DevNonce, FCntUp) pairs
(0,0), (0,1), (2,0), including the MIC and plaintext of every uplink.
