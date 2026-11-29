"""ARM64 guest only: Linux host class drivers talking to a real configfs gadget."""
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import termios
import time
import tty

SYS = Path("/sys")
UDC = "dummy_udc.1"
GADGETS = SYS / "kernel/config/usb_gadget"
OWN = GADGETS / "opi-zero2w-usb0"
SAVE = Path("/etc/armbian-config/usb0-function")
API = "/qa/api"
PROFILE_HELPER = "/opt/armbian-config-zero2w/share/armbian-config/usb0_gadget.py"
CLASSES = {"acm":("02","cdc_acm"), "ecm":("06","cdc_ether"), "ncm":("0d","cdc_ncm")}


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def attr(path, value):
    path.write_text(str(value)+"\n")


def wait(probe, message):
    end = time.monotonic()+8
    while time.monotonic() < end:
        value = probe()
        if value:
            return value
        time.sleep(.04)
    raise RuntimeError(message)


def host_with(product):
    for name in (SYS/"bus/usb/devices").glob("*/product"):
        try:
            if name.read_text().strip() == product:
                return name.parent.resolve()
        except FileNotFoundError:
            pass


def foreign(name, udc):
    gadget = GADGETS / name
    gadget.mkdir()
    attr(gadget/"idVendor","0x0525")
    attr(gadget/"idProduct","0xa4a7")
    (gadget/"strings/0x409").mkdir()
    attr(gadget/"strings/0x409/product",name)
    cfg = gadget/"configs/c.1"
    cfg.mkdir()
    func = gadget/"functions/acm.qa"
    func.mkdir()
    (cfg/"acm.qa").symlink_to(func)
    attr(gadget/"UDC",udc)
    return gadget


def serial(gadget_func, host):
    dev = "/dev/ttyGS" + (gadget_func/"port_num").read_text().strip()
    ports = [p for p in (SYS/"class/tty").glob("ttyACM*") if p.resolve().is_relative_to(host)]
    port, = ports
    def transfer(tx, rx):
        data = os.urandom(257) + bytes(range(256))
        assert os.write(tx, data) == len(data)
        buf = bytearray()
        while len(buf) < len(data):
            assert select.select([rx], [], [], 3)[0], "serial timeout"
            part = os.read(rx, len(data)-len(buf))
            assert part, "serial hangup"
            buf.extend(part)
        assert bytes(buf) == data
    with open(dev,"r+b",buffering=0) as a, open("/dev/"+port.name,"r+b",buffering=0) as b:
        for stream in (a,b):
            tty.setraw(stream.fileno(), termios.TCSANOW)
        transfer(a.fileno(), b.fileno())
        transfer(b.fileno(), a.fileno())


def net_host(iface, token):
    os.unshare(os.CLONE_NEWNET)
    print("ready",flush=True)
    assert input() == "moved"
    command("ip","addr","add","192.0.2.2/30","dev",iface)
    command("ip","link","set",iface,"up")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(.5)
        sock.bind(("192.0.2.2",48002))
        print("host-up",flush=True)
        assert input()=="send"
        for _ in range(16):
            sock.sendto(b"host"+token, ("192.0.2.1",48001))
            try:
                data, addr = sock.recvfrom(1600)
            except TimeoutError:
                continue
            assert addr == ("192.0.2.1",48001) and data == b"gadget"+token[::-1]
            return
        print("Host namespace diagnostics", command("ip","addr","show"), Path("/proc/net/dev").read_text(),
              Path("/proc/net/arp").read_text(), file=sys.stderr, flush=True)
        raise AssertionError("No USB network reply")



def ethernet(fn, host):
    gadget_if = (fn/"ifname").read_text().strip()
    host_if, = [p.name for p in (SYS/"class/net").iterdir() if p.resolve().is_relative_to(host)]
    addresses = [(SYS/"class/net"/n/"address").read_text().strip() for n in (gadget_if,host_if)]
    configured = [(fn/k).read_bytes().rstrip(b"\x00\r\n").decode().lower() for k in ("dev_addr","host_addr")]
    assert addresses == configured, (addresses, configured)
    token = os.urandom(1180)
    # Distinct namespaces force datagrams through the USB transport.
    proc = subprocess.Popen([sys.executable,"-IB",__file__,"host",host_if,token.hex()],
                            stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    try:
        assert select.select([proc.stdout],[],[],5)[0] and proc.stdout.readline().strip() == "ready"
        command("ip","link","set",gadget_if,"down")
        command("ip","link","set",host_if,"netns",str(proc.pid))
        command("ip","addr","add","192.0.2.1/30","dev",gadget_if)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(10)
                sock.bind(("192.0.2.1",48001))
                proc.stdin.write("moved\n"); proc.stdin.flush()
                assert select.select([proc.stdout],[],[],5)[0] and proc.stdout.readline().strip()=="host-up"
                command("ip","link","set",gadget_if,"up")
                proc.stdin.write("send\n"); proc.stdin.flush()
                data, addr = sock.recvfrom(1600)
                assert addr == ("192.0.2.2",48002) and data == b"host"+token
                sock.sendto(b"gadget"+token[::-1], addr)
                assert proc.wait(timeout=5) == 0
        finally:
            command("ip","addr","del","192.0.2.1/30","dev",gadget_if)
            command("ip","link","set",gadget_if,"down")
    except Exception:
        print("Network failure", gadget_if, host_if, command("ip","addr","show"), Path("/proc/net/dev").read_text(), Path("/proc/net/arp").read_text(), flush=True)
        raise
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        proc.stdin.close()
        proc.stdout.close()
    return addresses


def check(profile):
    product = "Orange Pi Zero 2W USB0 "+profile.upper()
    host = wait(lambda:host_with(product),"host did not enumerate "+product)
    wait(lambda:(host/"bNumInterfaces").read_text().strip()==str(2*len(profile.split("+"))), "interface count")
    interfaces = list(host.glob("*:*"))
    mac = None
    for kind in profile.split("+"):
        subclass, driver = CLASSES[kind]
        ctl, = [i for i in interfaces if (i/"bInterfaceClass").read_text().strip()=="02" and
                (i/"bInterfaceSubClass").read_text().strip()==subclass]
        wait(lambda:(ctl/"driver").resolve().name==driver,"expected host driver "+driver)
        func = OWN/"functions"/(kind+".usb0")
        if kind=="acm":
            serial(func, host)
        else:
            mac = ethernet(func, host)
    return int((host/"devnum").read_text()), mac


def main():
    assert (SYS/"firmware/devicetree/base/model").read_bytes()==b"Zero 2W USB0 dummy-hcd fixture\x00"
    sentinel = foreign("qa-unrelated","dummy_udc.0")
    other = wait(lambda:host_with("qa-unrelated"),"unrelated UDC not configured")
    serial(sentinel/"functions/acm.qa",other)
    original = (other/"devnum").read_text()
    # Even a matching directory name does not authorize adoption.
    OWN.mkdir()
    assert subprocess.run([API,"function","acm"],capture_output=True).returncode
    assert OWN.is_dir() and not (OWN/"UDC").read_text().strip() and not SAVE.exists()
    OWN.rmdir()
    # A different owner on the intended UDC must survive a failed bind.
    blocker = foreign("qa-usb0-owner",UDC)
    blocked = subprocess.run([API,"function","ecm"],capture_output=True,text=True)
    assert blocked.returncode and (blocker/"UDC").read_text().strip()==UDC
    assert not OWN.exists() and not SAVE.exists()
    attr(blocker/"UDC","")
    mac = None
    for profile in ("acm","ecm","ncm","acm+ecm","acm+ncm"):
        command(API,"function",profile)
        assert SAVE.read_text().strip()==profile and (OWN/"UDC").read_text().strip()==UDC
        first, pair = check(profile)
        status = command(API,"function","status")
        assert f"USB0 saved: {profile}" in status and f"USB0 managed function: {profile}" in status
        assert f"USB0 UDC: {UDC}" in status and "USB0 state: configured" in status
        if "acm" in profile:
            assert "USB0 serial: /dev/ttyGS" in status
        if pair:
            assert "USB0 network:" in status
        if pair:
            if mac is None:
                mac = pair
            assert pair==mac
        command(API,"function",profile)
        product = "Orange Pi Zero 2W USB0 "+profile.upper()
        assert int((host_with(product)/"devnum").read_text())==first
        root_hub = host_with(product).parent
        port_switch, = root_hub.glob("*:1.0/*-port1/disable")
        attr(port_switch, 1)
        wait(lambda:not host_with(product),"host kept disconnected USB device")
        attr(port_switch, 0)
        second, again = check(profile)
        assert second!=first and again==pair
        transfers = []
        if "acm" in profile:
            transfers.append("cdc_acm 513 bytes each way")
        if pair:
            kind = profile.split("+")[-1]
            transfers.append(f"{CLASSES[kind][1]} UDP host->gadget 1184 / gadget->host 1186 bytes")
        print(f"PASS {profile}: {', '.join(transfers)} before and after hub port reconnect; devnum {first} -> {second}",flush=True)
    # Force a real persistence failure after binding and verify rollback.
    previous_number = second
    command("mount","--bind",str(SAVE.parent),str(SAVE.parent))
    try:
        command("mount","-o","remount,bind,ro",str(SAVE.parent))
        failed = subprocess.run([API,"function","ecm"],capture_output=True,text=True)
        assert failed.returncode and "Read-only file system" in failed.stderr, failed
        assert SAVE.read_text().strip()=="acm+ncm"
        rebound, _ = check("acm+ncm")
        assert rebound != previous_number
    finally:
        command("umount",str(SAVE.parent))
    # Remove live state just as a reboot does, then invoke the service entry point.
    import runpy
    helper = runpy.run_path(PROFILE_HELPER)
    helper["clear"](UDC)
    saved_bytes = SAVE.read_bytes()
    (Path("/run/opi-zero2w-usb0")/"lock").unlink()
    Path("/run/opi-zero2w-usb0").rmdir()
    import configparser
    import shlex
    service = configparser.ConfigParser()
    service.read("/usr/lib/systemd/system/opi-zero2w-usb0.service")
    command(*shlex.split(service["Service"]["ExecStart"]))
    assert SAVE.read_bytes() == saved_bytes
    check("acm+ncm")
    command(API,"function","off"); command(API,"function","off")
    assert not OWN.exists() and not SAVE.exists()
    assert (sentinel/"UDC").read_text().strip()=="dummy_udc.0" and (other/"devnum").read_text()==original
    serial(sentinel/"functions/acm.qa",other)
    print("PASS busy USB0 refused, failed switch rolled back, saved restore/off, unrelated UDC retained enumeration and ACM exchange",flush=True)


if __name__=="__main__":
    if len(sys.argv)>1:
        net_host(sys.argv[2],bytes.fromhex(sys.argv[3]))
    else:
        main()
