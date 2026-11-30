# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent, pipe-only LoRaWAN 1.0.4 test server for the EU433 Class A node."""
import hmac
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.cmac import CMAC

JOIN_EUI = bytes.fromhex("0102030405060708")
DEV_EUI = bytes.fromhex("1020304050607080")
ADDR = struct.pack("<I", 0x26000042)
NET_ID = bytes.fromhex("130000")
UP_PAYLOAD = b"sensor"
FPORT = 10
RX2_HZ = 434665000
CHANNELS = (433175000, 433375000, 433575000)


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def aes(key, data, *, decrypt=False):
    cipher = Cipher(algorithms.AES(key), modes.ECB())
    ctx = cipher.decryptor() if decrypt else cipher.encryptor()
    return ctx.update(data) + ctx.finalize()


def mic(key, data):
    mac = CMAC(algorithms.AES(key))
    mac.update(data)
    return mac.finalize()[:4]


def block(tag, direction, counter, last):
    return bytes([tag, 0, 0, 0, 0, direction]) + ADDR + struct.pack("<I", counter) + bytes([0, last])


def payload(key, direction, counter, data):
    stream = b"".join(aes(key, block(1, direction, counter, i+1)) for i in range((len(data)+15)//16))
    return bytes(a ^ b for a, b in zip(data, stream))


@dataclass
class Downlink:
    wire: bytes
    delay_us: int
    freq: int
    sf: int


# Window, ACK bit and application payload for each confirmed uplink.
EXCHANGES = [(1, True, b"first-rx1"), (2, True, b"second-rx2"),
             (2, True, b"resumed-rx2"), (1, False, b"no-ack")]


class NetworkServer:
    def __init__(self, key, join_window, *, drop=()):
        self.key = key
        self.join_window = join_window
        self.nwk = self.app = None
        self.drop = set(drop)
        self.nonces = []
        self.uplinks = []
        self.join_count = 0
        self.next_up = self.next_down = 0

    def uplink(self, wire, hz, sf):
        check(any(abs(hz - ch) <= 50 for ch in CHANNELS), f"Unexpected EU433 uplink frequency {hz}")
        check(7 <= sf <= 12, f"Unexpected EU433 SF {sf}")
        if wire[:1] == b"\x00":
            check(len(wire) == 23, "Repeated or malformed join request")
            check(wire[1:17] == JOIN_EUI[::-1]+DEV_EUI[::-1], "Join identity mismatch")
            check(hmac.compare_digest(wire[-4:], mic(self.key, wire[:-4])), "JoinRequest MIC")
            nonce = wire[17:19]
            number = int.from_bytes(nonce, "little")
            check(not self.nonces or number > self.nonces[-1], "Reused DevNonce")
            self.nonces.append(number)
            join_nonce = (self.join_count + 1).to_bytes(3, "little")
            self.next_up = self.next_down = 0
            material = join_nonce + NET_ID + nonce + bytes(7)
            self.nwk = aes(self.key, b"\x01" + material)
            self.app = aes(self.key, b"\x02" + material)
            body = b"\x20" + join_nonce + NET_ID + ADDR + b"\x00\x01"
            accept = body[:1] + aes(self.key, body[1:] + mic(self.key, body), decrypt=True)
            self.join_count += 1
            rx1 = self.join_window == 1
            return Downlink(accept, 5000000 if rx1 else 6000000, hz if rx1 else RX2_HZ, sf if rx1 else 12)

        up = self.next_up
        check(self.nwk is not None and up < len(EXCHANGES), "Unexpected data uplink")
        check(len(wire) >= 13 and wire[0] == 0x80 and wire[1:5] == ADDR, "Expected ConfirmedDataUp")
        check(int.from_bytes(wire[6:8], "little") == (up & 0xffff), f"Unexpected FCntUp, expected {up}")
        body = wire[:-4]
        check(hmac.compare_digest(wire[-4:], mic(self.nwk, block(0x49, 0, up, len(body)) + body)), "Uplink MIC")
        pos = 8 + (body[5] & 15)
        check(body[pos] == FPORT and payload(self.app, 0, up, body[pos+1:]) == UP_PAYLOAD,
              "Uplink FPort or decrypted application payload")
        self.uplinks.append((self.nonces[-1], up))
        self.next_up += 1
        if (self.nonces[-1], up) in self.drop:
            return None

        window, ack, data = EXCHANGES[up]
        down = self.next_down
        body = b"\x60" + ADDR + bytes([0x20 if ack else 0]) + struct.pack("<H", down & 0xffff) + bytes([FPORT])
        body += payload(self.app, 1, down, data)
        frame = body + mic(self.nwk, block(0x49, 1, down, len(body)) + body)
        self.next_down += 1
        return Downlink(frame, window*1000000, hz if window == 1 else RX2_HZ, sf if window == 1 else 12)


class RadioTwin:
    """Memory-backed SX1262 command, FIFO, IRQ and virtual receive-window fixture."""
    def __init__(self, server):
        self.server = server
        self.reg = bytearray(65536)
        self.reg[0x320:0x326] = b"SX1261"  # hardware version string used by SX1262
        self.fifo = bytearray(256)
        self.tx_base = self.rx_base = self.length = self.rx_length = 0
        self.dio1 = self.irq = self.event = self.due = 0
        self.mode = 2  # standby RC
        self.packet_type = 1
        self.pending = None
        self.windows = []
        self.tuning = []

    def airtime(self, n, crc):
        # LoRa explicit header, BW125. Returns microseconds.
        symbol = (1 << self.sf) * 8
        numerator = 8*n - 4*self.sf + 28 + 16*crc - 20*self.implicit
        blocks = max(0, math.ceil(numerator / (4*(self.sf-2*self.ldro))))
        return round((self.preamble + 4.25 + 8 + blocks*(4+self.cr)) * symbol)

    def transmit(self, now, rx_switch):
        check(not rx_switch and self.packet_type == 1 and self.bw == 4 and not self.iq and self.crc,
              "Invalid SX1262 uplink settings")
        check(self.pending is None, "Unexpected duplicate TX")
        self.mode = 6
        wire = bytes(self.fifo[self.tx_base:self.tx_base+self.length])
        self.pending = self.server.uplink(wire, self.hz, self.sf)
        self.uplink_end = now + self.airtime(self.length, self.crc)
        self.due, self.event = self.uplink_end, 1  # TxDone
        self.windows.append([])
        self.tuning.append((self.hz, self.sf))

    def receive(self, now, rx_switch, ticks):
        self.mode = 5
        if ticks == 0xffffff:  # continuous RX used internally for chip RNG
            return
        check(rx_switch and self.iq and self.bw == 4, "Unexpected RX")
        packet = self.pending
        timeout = round(ticks * 15.625)
        arrival = self.uplink_end + packet.delay_us if packet else 0
        # The endpoint only sees a scheduled preamble, its tuning and
        # its chip timeout. The window ordinal does not route the reply.
        delivered = (packet is not None and now <= arrival < now+timeout and abs(self.hz-packet.freq) <= 50
                     and self.sf == packet.sf)
        self.windows[-1].append((now-self.uplink_end, timeout, self.hz, self.sf, delivered))
        if delivered:
            self.rx_length = len(packet.wire)
            self.fifo[self.rx_base:self.rx_base+self.rx_length] = packet.wire
            self.due = self.uplink_end + packet.delay_us + self.airtime(self.rx_length, 0)
            self.event = 2  # RxDone
            self.pending = None
        else:
            self.due, self.event = now+timeout, 0x200  # RxTimeout

    def exchange(self, now, rx_switch, tx):
        op, args = tx[0], tx[1:]
        if self.event and now >= self.due:
            self.irq |= self.event
            self.event = 0
        rx = bytearray(len(tx))
        if len(rx) > 1:
            rx[1] = self.mode << 4 | 2
        if op in (0x80, 0x84):
            self.mode = 2
        elif op in (0x0d, 0x1d):
            addr = int.from_bytes(args[:2], "big")
            if op == 0x0d:
                self.reg[addr:addr+len(tx)-3] = tx[3:]
            else:
                rx[4:] = self.reg[addr:addr+len(tx)-4]
        elif op == 0x8a:
            self.packet_type, = args
        elif op == 0x11:
            rx[2] = self.packet_type
        elif op == 0x86:
            self.hz = round(int.from_bytes(args, "big") * 32000000 / (1 << 25))
        elif op == 0x8b and self.packet_type == 1:
            self.sf, self.bw, self.cr, self.ldro = args[:4]
        elif op == 0x8c and self.packet_type == 1:
            self.preamble = int.from_bytes(args[:2], "big")
            self.implicit, self.length, self.crc, self.iq = args[2:6]
        elif op == 0x8f:
            self.tx_base, self.rx_base = args
        elif op == 0x0e:
            self.fifo[args[0]:args[0]+len(args)-1] = args[1:]
        elif op == 0x08:
            self.dio1 = int.from_bytes(args[2:4], "big")
        elif op == 0x02:
            self.irq &= ~int.from_bytes(args[:2], "big")
        elif op == 0x12:
            rx[2:4] = self.irq.to_bytes(2, "big")
        elif op == 0x13:
            rx[2:4] = bytes([self.rx_length, self.rx_base])
        elif op == 0x1e:
            rx[3:] = self.fifo[args[0]:args[0]+len(rx)-3]
        elif op == 0x83:
            self.transmit(now, rx_switch)
        elif op == 0x82:
            self.receive(now, rx_switch, int.from_bytes(args, "big"))
        elif op not in (0x00,0x07,0x14,0x15,0x17,0x88,0x89,0x8b,0x8c,0x8e,0x93,0x95,0x96,0x98,0x9d,0x9f,0xa0,0xc0):
            raise AssertionError(f"Unexpected SX1262 command {op:#04x}")
        # A future event is raised by the virtual clock, an already latched IRQ stays high.
        due = self.due if (self.irq | self.event) & self.dio1 else 0
        return due, rx


def run_node(binary, files, server, steps, *, crash_at_tx=None):
    radio = RadioTwin(server)
    proc = subprocess.Popen([binary, *files, str(steps)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    output = []
    try:
        for line in proc.stdout:
            line = line.rstrip()
            if line.startswith("SPI "):
                _, usec, switch, cmd = line.split()
                due, response = radio.exchange(int(usec), int(switch), bytes.fromhex(cmd))
                if cmd.startswith("83") and len(radio.windows) == crash_at_tx:
                    # The server has the wire frame. The node is blocked inside
                    # sendReceive/activateOTAA, before it can commit a reply.
                    proc.kill()
                    check(proc.wait(timeout=5) == -9, "Expected SIGKILL at RF boundary")
                    return output, list(zip(radio.tuning, radio.windows, strict=True))
                proc.stdin.write(f"{due} {response.hex()}\n")
                proc.stdin.flush()
            else:
                output.append(line)
        check(proc.wait(timeout=5) == 0, f"Node failed: {output}")
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        proc.stdin.close()
        proc.stdout.close()
    check(radio.pending is None, "Scheduled downlink was not consumed")
    return output, list(zip(radio.tuning, radio.windows, strict=True))


def check_windows(trace, expected_window, *, join=False):
    (up_hz, up_sf), records = trace
    check(len(records) == expected_window, f"Expected {expected_window} RX window(s), got {records}")
    for i, (opened, timeout, hz, sf, delivered) in enumerate(records):
        target = (5_000_000 if join else 1_000_000) + i*1_000_000
        expect_hz, expect_sf = (up_hz, up_sf) if i == 0 else (RX2_HZ, 12)
        check(target-20_000 <= opened <= target < opened+timeout, f"RX{i+1} timing: {opened}, {timeout}")
        check(abs(hz-expect_hz) <= 50 and sf == expect_sf, f"RX{i+1} tuning: {hz}, SF{sf}")
        check(delivered == (i+1 == expected_window), f"Unexpected delivery in RX{i+1}")
        print(f"  RX{i+1}: opens +{opened/1000:.2f} ms, {hz/1e6:.3f} MHz SF{sf}/BW125, "
              + ("RxDone" if delivered else "RxTimeout"))


def scenario(cli, twin, join_window, *, recovery=False):
    key = os.urandom(16)
    server = NetworkServer(key, join_window)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        config, keys, state = (root/n for n in ("config","keys","state"))
        state.mkdir(mode=0o700)
        config.write_text("schema=1\nenabled=false\nwiring_verified=false\nregion=EU433\nclass=A\n"
                          "activation=OTAA-1.0.4\nspidev=auto\ninterval_seconds=300\nfport=10\n"
                          "confirmed=true\npayload_hex="+UP_PAYLOAD.hex()+"\n")
        keys.touch(mode=0o600)
        keys.write_text(f"join_eui={JOIN_EUI.hex()}\ndev_eui={DEV_EUI.hex()}\napp_key={key.hex()}\n")
        for path in (config, keys):
            path.chmod(0o600)
        files = [config, keys, state]
        subprocess.run([cli, "provision", *files], check=True, capture_output=True)
        if recovery:
            server.drop.add((0, 0))
            logs, windows = run_node(twin, files, server, 2)
            check(server.uplinks == [(0, 0)], "Server did not receive the lost-reply uplink")
            check(len(windows[-1][1]) == 2 and not any(x[-1] for x in windows[-1][1]), "Both RX windows must expire")
            check(any(x.startswith("uplink_result=0 ack=0 downlink_bytes=0") for x in logs), "Lost reply marked as delivery")
            run_node(twin, files, server, 1, crash_at_tx=1)
            check(server.uplinks == [(0, 0), (0, 1)], "Old session did not advance FCntUp")
            check((state/"state").read_text().splitlines()[3] == "-", "Uncertain RF session survived process death")
            run_node(twin, files, server, 1, crash_at_tx=1)  # lose the next JoinAccept too
            logs, _ = run_node(twin, files, server, 2)
            check(server.nonces == [0, 1, 2], "DevNonce after interrupted join")
            check(server.uplinks == [(0, 0), (0, 1), (2, 0)], "Unexpected frame after fresh OTAA")
            check("session_restored" not in logs and any("ack=1" in x for x in logs), "Recovery failed")
            print("PASS lost RX1+RX2; SIGKILL during data and join; server verified DevNonce 0,1,2 and per-session FCntUp 0/1 -> 0")
            return
        before, windows = run_node(twin, files, server, 3)
        check(len(windows) == 3, "Unexpected number of frames before restart")
        print(f"OTAA JoinRequest MIC OK, DevNonce=0; JoinAccept in RX{join_window}")
        check_windows(windows[0], join_window, join=True)
        check([line for line in before if line.startswith("join_result=")] == ["join_result=-1118"]
              and server.join_count == 1, "Expected one new RadioLib session")
        check("session_restored" not in before, "Unexpected initial session")
        saved = (state/"state").read_bytes()
        status = subprocess.check_output([cli, "status", *files], text=True)
        check("saved_session=1" in status and (state/"state").read_bytes()==saved, "Persisted session")
        after, resumed_windows = run_node(twin, files, server, 2)
        check(len(resumed_windows) == 2, "Unexpected number of frames after restart")
        check(after.count("session_restored")==1 and not any(l.startswith("join_result=") for l in after), "Rejoin on restart")
        states = [[l for l in lines if l.startswith("STATE ")] for lines in (before, after)]
        check(len(states[0]) == 4 and len(states[1]) == 3, "Missing committed state boundary")
        check(states[0][-1] == states[1][0], "Counters, DevAddr or DevNonce changed across restart")
        for logged, up in zip(states[0][2:] + states[1][1:], range(4), strict=True):
            _, active, address, last_up, _, last_down, nonce = logged.split()
            check((active, int(address), int(last_up), int(last_down), nonce) ==
                  ("1", int.from_bytes(ADDR,"little"), up, up, "1"), f"Node session mismatch: {logged}")
        events = [line for line in before+after if line.startswith("uplink_result=")]
        for count, (logged, (window, ack, data), trace) in enumerate(zip(
                events, EXCHANGES, windows[1:]+resumed_windows, strict=True)):
            if count == 2:
                print("Restart: session restored from disk; last FCntUp/FCntDown=1/1, next DevNonce=1")
            print(f"ConfirmedDataUp FCntUp={count}, MIC and payload OK; FCntDown={count}, ACK={int(ack)}")
            check_windows(trace, window)
            expected = f"uplink_result={window} ack={int(ack)} downlink_bytes={len(data)} downlink_port={FPORT} downlink_hex={data.hex()}"
            check(logged == expected, f"Downlink was not delivered correctly: {logged}")
        check((server.join_count,server.next_up,server.next_down)==(1,4,4), "Server session counters")
        print("PASS EU433 Class A: one authenticated OTAA, confirmed uplinks and RX1/RX2, clean restart, ACK=0 control")


if __name__ == "__main__":
    for join_window in (1, 2):
        scenario(*sys.argv[1:], join_window)

    scenario(*sys.argv[1:], 1, recovery=True)
