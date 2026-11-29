"""Validate the Zero 3W HAT routes and the Linux UART0 console hand-off."""
import subprocess

from dt_clock_overlay import env_names, replace_env_names
from uart_routes import cells, enabled, strings

UPS = "dfr0528"
RADIO = "sx1262-l76k"
TWI = "/soc@3000000/twi@2510000"
SPI = "/soc@3000000/spi@2543000"
UART = "/soc@3000000/uart@2500000"
PIO = "/soc@3000000/pinctrl@2000000"
TEST = "/soc@3000000/pinctrl_test@2000000"
MASK = "systemd.mask=serial-getty@ttyS0.service"
PARK = "opi_a733_hat_console"
LINES = {"reset-gpios": (1, 5, 1), "busy-gpios": (1, 8, 0),
         "dio1-gpios": (3, 2, 0), "rxen-gpios": (4, 13, 0)}


def endpoints(nodes, bus, address=None):
    return {p for p, v in nodes.items() if p.rpartition("/")[0] == bus
            and v.get("status", b"okay\0") in (b"okay\0", b"ok\0")
            and "reg" in v and (address is None or cells(v["reg"]) == [address])}


def available(nodes, key, saved):
    if key == UPS:
        if endpoints(nodes, TWI, 0x10):
            raise ValueError("TWI0 address 0x10 already has a device")
        return
    native = {SPI + "/spidev@0", SPI + "/spidev@1"}
    if (enabled(nodes, SPI) or endpoints(nodes, SPI) != native or
            any(strings(nodes[p]["compatible"]) != ["rohm,dh2228fv"] for p in native)
            or any(k.startswith("spi3-cs") for k in saved)):
        raise ValueError("Release the existing SPI3 route and clients before selecting the HAT")
    if strings(nodes[TEST]["compatible"]) != ["allwinner,sunxi-pinctrl-test"]:
        raise ValueError("Unknown owner of the debug pinctrl test route")


def serial_args(env):
    for field in ("extraargs", "extraboardargs", "consoleargs"):
        for token in env.get(field, "").split():
            if token.split("=")[0] in {"console", "earlycon", "earlyprintk", "kgdboc"}:
                raise ValueError(f"Resolve explicit serial boot arguments in {field} first")


def console(text, env, enable):
    args = env_names(text, "extraargs")
    if enable:
        serial_args(env)
        old = [env.get("console", "-"), env.get("earlycon", "-"), "keep" if MASK in args else "add"]
        if PARK in env or old[0] not in ("-", "both", "serial", "display", "none") or old[1] not in ("-", "on", "off"):
            raise ValueError("Unknown or already saved UART0 console policy")
        text = replace_env_names(text, PARK, old)
        text = replace_env_names(text, "console", ["display"])
        text = replace_env_names(text, "earlycon", ["off"])
        if MASK not in args:
            args.append(MASK)
    else:
        validate_console(env)
        old_console, old_early, mask = env[PARK].split()
        text = replace_env_names(text, PARK, [])
        for name, value in (("console", old_console), ("earlycon", old_early)):
            text = replace_env_names(text, name, [] if value == "-" else [value])
        if mask == "add":
            args.remove(MASK)
    return replace_env_names(text, "extraargs", args)


def validate_console(env):
    serial_args(env)
    saved = env.get(PARK, "").split()
    if (env.get("console") != "display" or env.get("earlycon") != "off"
            or env.get("extraargs", "").split().count(MASK) != 1 or len(saved) != 3
            or saved[0] not in ("-", "both", "serial", "display", "none")
            or saved[1] not in ("-", "on", "off") or saved[2] not in ("add", "keep")):
        raise ValueError("The saved L76K UART0 console hand-off is inconsistent")


def validate(nodes, selected, claims):
    if UPS in selected:
        child = TWI + "/ups@10"
        if (not enabled(nodes, TWI) or endpoints(nodes, TWI, 0x10) != {child}
                or strings(nodes[child]["compatible"]) != ["dfrobot,dfr0528"]):
            raise ValueError("DFR0528 requires active TWI0 and exclusive address 0x10")
    if RADIO not in selected:
        return
    radio = SPI + "/radio@0"
    if (not enabled(nodes, SPI) or endpoints(nodes, SPI) != {radio} or cells(nodes[radio]["reg"]) != [0]
            or strings(nodes[radio]["compatible"]) != ["semtech,sx1262", "armbian,spi-dev"]
            or cells(nodes[radio]["spi-max-frequency"]) != [500000]
            or {"spi-cpha", "spi-cpol", "spi-cs-high", "spi-3wire"} & nodes[radio].keys()
            or any(k.startswith("spi3-cs") for k in selected)):
        raise ValueError("The shield needs exclusive SPI3 CS0, mode 0, 500 kHz")
    handle, = cells(nodes[PIO]["phandle"])
    for prop, spec in {"cs-gpios": (1, 7, 1), **LINES}.items():
        owner = SPI if prop == "cs-gpios" else radio
        bank, line, flag = spec
        pad = f"P{chr(65+bank)}{line}"
        if cells(nodes[owner].get(prop, b"")) != [handle, bank, line, flag] or claims.get(pad) != {owner}:
            raise ValueError(f"{pad} must be exclusively assigned to {prop} on the shield")
    if (not enabled(nodes, UART) or enabled(nodes, TEST) or nodes["/aliases"].get("serial0") != UART.encode()+b"\0"
            or nodes["/aliases"].get("spi3") != SPI.encode()+b"\0"
            or any(claims.get(pad) != {UART} for pad in ("PB9", "PB10"))
            or strings(nodes[UART]["compatible"]) != ["allwinner,uart-v100"]):
        raise ValueError("The L76K needs UART0 on PB9/PB10 and release of the vendor pin test")
    for index, function in ((0, "uart0"), (1, "gpio_in")):
        ref = nodes[UART][f"pinctrl-{index}"]
        group, = [p for p, v in nodes.items() if v.get("phandle") == ref]
        if (group.rpartition("/")[0] != PIO or strings(nodes[group]["pins"]) != ["PB9","PB10"]
                or strings(nodes[group]["function"]) != [function]):
            raise ValueError("Unexpected L76K UART0 pinmux")


def gnss_ready(sysroot, cmdline):
    """Check the live tty without opening it or changing line settings."""
    from h616_uart import busy

    dt = sysroot / "firmware/devicetree/base"
    uart = dt / UART.lstrip("/")
    pio = dt / PIO.lstrip("/")
    test = dt / TEST.lstrip("/")
    group = pio / "opi-hat-uart0"
    tty = sysroot / "class/tty/ttyS0/device"
    if (not tty.exists() or not group.is_dir() or (test/"status").read_bytes() != b"disabled\0"
            or (dt/"aliases/serial0").read_bytes() != UART.encode()+b"\0"
            or (group/"pins").read_bytes() != b"PB9\0PB10\0"
            or (group/"function").read_bytes() != b"uart0\0"
            or (uart/"pinctrl-0").read_bytes() != (group/"phandle").read_bytes()
            or not any((p/"of_node").resolve() == uart.resolve() and (p/"driver").is_dir()
                       for p in (tty.resolve(), *tty.resolve().parents))):
        raise ValueError("Boot the Waveshare profile and check the live UART0 driver first")
    args = cmdline.read_text().split()
    if MASK not in args or any(a.startswith(("earlyprintk", "earlycon", "console=ttyS0", "kgdboc=ttyS0")) for a in args):
        raise ValueError("The running kernel still has a serial console policy or lacks the ttyS0 getty mask")
    state = subprocess.run(["systemctl", "is-enabled", "serial-getty@ttyS0.service"],
                           capture_output=True, text=True, timeout=8).stdout.strip()
    holder = busy("ttyS0")
    if state not in ("masked", "masked-runtime") or holder:
        raise ValueError(f"UART0 is reserved: getty={state}, owner={holder or 'none'}")
    return "L76K: /dev/ttyS0 available for gpsd, 9600 8N1, pins 8/10"
