# Zero 3W header HATs on Armbian Trixie

Open **System → Hardware → A733 header buses (A733IO)**. Changes are saved to
`/boot/armbianEnv.txt` for the next boot. **Rollback** in A733IO restores a saved change.

## DFR0528 battery

Select **DFR0528 battery on TWI0 → Enable**. The same control is available in
**Device Tree Overlays → DFR0528 UPS**. Install the board helper package matching
the kernel first. The HAT firmware presents the fuel gauge at I²C address
`0x10`. Physical 3 is PB3/SDA and 5 is PB2/SCL. A previously disabled bus starts
at 100 kHz. An active TWI0 keeps its selected frequency. Disabling the battery
leaves the shared bus available for other devices.

Linux reports integral percent in `/sys/class/power_supply/dfr0528-*/capacity`
and microvolts in `voltage_now`. Run `upower -e` to find the battery, then
`upower -i DEVICE_PATH` to inspect its properties. The MAX17043 and DFR0528 I²C
interface supply no charging flag. The driver reports `status=Unknown`.

## Waveshare SX1262 433 MHz / L76K

Select **Waveshare SX1262 + L76K → Enable shield and move console to display**.
The boot change releases the vendor pin test and selects the following routes.

| Function | Physical header | A733 |
|---|---:|---|
| SPI3 SCLK / MOSI / MISO | 23 / 19 / 21 | PE1 / PE2 / PE3 |
| Radio NSS, active low | 40 | PB7, kernel GPIO CS0 |
| RESET, active low | 12 | PB5 |
| BUSY / DIO1 | 38 / 36 | PB8 / PD2 |
| Antenna switch, high selects receive | 31 | PE13 |
| UART0 host TX / RX, L76K at 9600 8N1 | 8 / 10 | PB9 / PB10 |

The profile exposes one `/dev/spidev3.0` endpoint, mode 0, 500 kHz. Linux SPI
owns PB7 for each transaction. A client opens spidev and leaves CS handling to
the kernel. Native CS0/CS1 on 24/26 keep their existing non-SPI owners.
On the stock DT this leaves the camera clock on 24. The udev rule binds
spidev to the specific Semtech OF node. Selecting the profile starts no
protocol service and sends no radio commands.

Linux moves its console to the display, turns off early serial logging and
masks the serial getty on ttyS0. U-Boot can still print to the UART before
Linux starts. After reboot choose **Check live UART0 before starting gpsd**.
It checks the live pinmux, tty driver, kernel command line, getty and open
descriptors. With a free port, use `DEVICES="/dev/ttyS0"`,
`GPSD_OPTIONS="-n -b -s 9600"` and `USBAUTO="false"` in the existing gpsd
configuration. Select Waveshare and that device in GNSS01 when the optional
opi-gnss provider is installed. Switching the profile off restores the previous
Linux console policy. Stop an independently configured gpsd reader before
returning the UART to login use.

[Waveshare product](https://www.waveshare.com/product/raspberry-pi/sx1262-lorawan-hat.htm) ·
[Vendor SPI driver](https://github.com/orangepi-xunlong/linux-orangepi/blob/2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f/bsp/drivers/spi-ng/spi-sunxi.c) ·
[GNSS provider](../gnss/README.md) · [Offline checks](../../tests/hardware/a733-hats/)
