#!/usr/bin/python3
"""Manage the Zero 2W USB0 configfs gadget. Physical controller identity comes from OF."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DT = Path("/sys/firmware/devicetree/base")
UDCS = Path("/sys/class/udc")
CONFIGFS = Path("/sys/kernel/config")
GADGET = CONFIGFS / "usb_gadget/opi-zero2w-usb0"
RUN = Path("/run/opi-zero2w-usb0")
SAVED = Path("/etc/armbian-config/usb0-function")
PROFILES = ("off", "acm", "ecm", "ncm", "acm+ecm", "acm+ncm")
FUNCTIONS = {"acm.usb0", "ecm.usb0", "ncm.usb0"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def text(path):
    return path.read_text().strip()


def set_attr(path, value):
    # A newline is required for unbinding an active configfs UDC.
    path.write_text(str(value) + "\n")


def saved_profile():
    profile = text(SAVED) if SAVED.exists() else "off"
    require(profile in PROFILES, "Invalid saved USB0 profile")
    return profile


def save(profile):
    if saved_profile() == profile:
        return
    if profile == "off":
        SAVED.unlink()
    else:
        SAVED.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=SAVED.parent, delete=False, mode="w") as f:
            try:
                os.fchmod(f.fileno(), 0o644)
                f.write(profile + "\n")
                f.flush()
                os.fsync(f.fileno())
                os.replace(f.name, SAVED)
            finally:
                Path(f.name).unlink(missing_ok=True)
    fd = os.open(SAVED.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def usb0(dt, udcs):
    compat = (dt / "compatible").read_bytes().split(b"\0")
    require({b"xunlong,orangepi-zero2w", b"allwinner,sun50i-h618"} <= set(compat),
            "USB0 functions require Orange Pi Zero 2W")
    node = (dt / "soc/usb@5100000").resolve()
    if ((node / "dr_mode").read_bytes().rstrip(b"\0") != b"peripheral" or
            (node / "status").read_bytes().rstrip(b"\0") not in (b"ok", b"okay")):
        return None
    matches = []
    for entry in udcs.glob("*"):
        device = (entry / "device").resolve()
        origin = next((part / "of_node" for part in (device, *device.parents)
                       if (part / "of_node").exists()), None)
        if origin and origin.resolve() == node:
            matches.append(entry.name)
    require(len(matches) <= 1, "Ambiguous UDCs for Zero 2W USB0")
    return matches[0] if matches else None


def identity():
    # Stable across cable reconnects and changes between ECM and NCM.
    mid = text(Path("/etc/machine-id"))
    require(len(mid) == 32 and all(c in "0123456789abcdef" for c in mid) and int(mid, 16),
            "A valid machine-id is required for the USB0 identity")
    def derive(tag):
        return hashlib.sha256(("opi-zero2w-usb0:" + tag + ":" + mid).encode()).digest()
    def mac(tag):
        return (b"\x02" + derive(tag)[:5]).hex(":")
    return derive("serial")[:8].hex(), mac("device"), mac("host")


def marker():
    st = GADGET.stat()
    return f"{st.st_dev}:{st.st_ino}"


def inspect(udc):
    """Return the owned bound profile. Refuse foreign trees before any writes."""
    if not GADGET.exists():
        return "off"
    owner = RUN / "owner"
    require(owner.is_file() and text(owner) == marker(), "Gadget name is owned by another configuration")
    cfg = GADGET / "configs/c.1"
    require(all(p == cfg for p in (GADGET / "configs").iterdir()), "Unexpected gadget configuration")
    funcs = {p.name for p in (GADGET / "functions").iterdir()}
    require(funcs <= FUNCTIONS, "Unexpected gadget functions")
    for folder in (GADGET / "strings", cfg / "strings"):
        if folder.exists():
            require(all(p.name == "0x409" for p in folder.iterdir()), "Unexpected gadget language")
    links = set()
    if cfg.exists():
        for p in cfg.iterdir():
            if p.is_symlink():
                require(p.name in funcs and p.resolve() == GADGET / "functions" / p.name,
                        "Unexpected gadget function link")
                links.add(p.name)
    bound = text(GADGET / "UDC")
    if not bound:
        return "off"
    require(bound == udc, "Managed gadget is bound outside the selected USB0 controller")
    profile = "+".join(sorted(n.split(".")[0] for n in links))
    require(profile in PROFILES and links == funcs, "Unexpected bound USB0 profile")
    return profile


def clear(udc):
    if not GADGET.exists():
        return
    inspect(udc)
    if text(GADGET / "UDC"):
        set_attr(GADGET / "UDC", "")
    cfg = GADGET / "configs/c.1"
    for name in sorted(FUNCTIONS):
        if (cfg / name).is_symlink():
            (cfg / name).unlink()
    for path in (cfg / "strings/0x409", cfg, *(GADGET / "functions").iterdir(), GADGET / "strings/0x409"):
        if path.exists():
            path.rmdir()
    GADGET.rmdir()
    (RUN / "owner").unlink()


def bind(profile, udc, ids):
    serial, dev_mac, host_mac = ids
    GADGET.mkdir()
    try:
        (RUN / "owner").write_text(marker())
    except OSError:
        GADGET.rmdir()
        raise
    composite = "+" in profile
    vendor, product = ("0x1d6b", "0x0104") if composite else (
        "0x0525", "0xa4a7" if profile == "acm" else "0xa4a1")
    for key, value in (("idVendor", vendor), ("idProduct", product), ("bcdUSB", "0x0200"),
                       ("bDeviceClass", "0xef" if composite else "0x02"),
                       ("bDeviceSubClass", 2 if composite else 0), ("bDeviceProtocol", 1 if composite else 0)):
        set_attr(GADGET / key, value)
    strings = GADGET / "strings/0x409"
    strings.mkdir()
    set_attr(strings / "manufacturer", "Armbian")
    set_attr(strings / "product", f"Orange Pi Zero 2W USB0 {profile.upper()}")
    set_attr(strings / "serialnumber", f"{serial}-{profile}")
    cfg = GADGET / "configs/c.1"
    cfg.mkdir()
    (cfg / "strings/0x409").mkdir()
    set_attr(cfg / "strings/0x409/configuration", profile.upper())
    for kind in profile.split("+"):
        func = GADGET / "functions" / (kind + ".usb0")
        func.mkdir()
        if kind in ("ecm", "ncm"):
            set_attr(func / "dev_addr", dev_mac)
            set_attr(func / "host_addr", host_mac)
        (cfg / func.name).symlink_to(func)
    set_attr(GADGET / "UDC", udc)


@contextmanager
def locked(*, write):
    if write:
        RUN.mkdir(mode=0o755, exist_ok=True)
    path = RUN / "lock"
    try:
        stream = path.open("a" if write else "r")
    except FileNotFoundError:
        if write:
            raise
        # A status read before the first selection creates no runtime files.
        yield
        return
    with stream:
        fcntl.flock(stream, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
        yield


def apply(action, requested):
    with locked(write=True):
        udc = usb0(DT, UDCS)
        saved = saved_profile()
        profile = saved if action == "restore" else requested
        if action == "restore" and not udc:
            return
        ids = None
        if profile != "off":
            require(udc, "No peripheral USB0 UDC. Select device role, reboot and check USB0.")
            ids = identity()
            for module in ["libcomposite", *("usb_f_" + name for name in profile.split("+"))]:
                subprocess.run(["modprobe", module], check=True)
            if not os.path.ismount(CONFIGFS):
                subprocess.run(["mount", "-t", "configfs", "configfs", CONFIGFS], check=True)
        old = inspect(udc)
        if old == "off" and profile != "off":
            owner = text(UDCS / udc / "function")
            require(not owner, f"USB0 UDC {udc} already serves {owner}")
        if old == profile and (old != "off" or not GADGET.exists()):
            if action == "set":
                save(profile)
            return
        try:
            clear(udc)
            if profile != "off":
                bind(profile, udc, ids)
            if action == "set":
                save(profile)
        except (OSError, ValueError, KeyboardInterrupt) as exc:
            try:
                clear(udc)
                if old != "off":
                    bind(old, udc, ids or identity())
                if action == "set":
                    save(saved)
            except (OSError, ValueError) as recovery:
                raise ValueError(f"USB0 change failed ({exc}); recovery failed ({recovery})") from exc
            raise


def status():
    with locked(write=False):
        udc = usb0(DT, UDCS)
        result = dict(saved=saved_profile(), udc=udc, managed=inspect(udc))
        if udc:
            for field in ("state", "current_speed", "function"):
                result[field] = text(UDCS / udc / field) or None
        for item in (GADGET / "functions").glob("*"):
            if item.name == "acm.usb0":
                result["serial"] = "/dev/ttyGS" + text(item/"port_num")
            elif item.name in ("ecm.usb0","ncm.usb0"):
                result["network"] = text(item/"ifname")
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status")
    sub.add_parser("restore")
    sub.add_parser("set").add_argument("profile", choices=PROFILES)
    args = parser.parse_args()
    if args.action == "status":
        result = status()
        print("USB0 saved:", result["saved"])
        print("USB0 UDC:", result["udc"] or "unavailable")
        for field in ("state", "current_speed", "function"):
            if field in result:
                print(f"USB0 {field}:", result[field] or "none")
        print("USB0 managed function:", result["managed"])
        for field in ("serial","network"):
            if field in result:
                print(f"USB0 {field}:", result[field])
    else:
        apply(args.action, getattr(args, "profile", None))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
