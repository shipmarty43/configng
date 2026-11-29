import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "share/armbian-config"))
import a733_hats as hats
import a733_io as io


class ConsoleTest(unittest.TestCase):
    def test_restore(self):
        for text in ("", "console=serial\nearlycon=on\nextraargs=quiet\n",
                     f"console=both\nextraargs={hats.MASK} quiet\n"):
            selected = hats.console(text, io.environment(text), True)
            restored = hats.console(selected, io.environment(selected), False)
            self.assertEqual(io.environment(restored), io.environment(text))

    def test_foreign_console_and_saved_policy(self):
        for text in ("extraargs=earlycon\n", "extraboardargs=console=ttyS0,115200\n",
                     f"{hats.PARK}=display off keep\n"):
            with self.assertRaises(ValueError):
                hats.console(text, io.environment(text), True)

    def test_live_gate(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            dt = root / "firmware/devicetree/base"
            files = {hats.UART + "/pinctrl-0": b"abcd", hats.TEST + "/status": b"disabled\0",
                     "/aliases/serial0": hats.UART.encode()+b"\0"}
            group = hats.PIO + "/opi-hat-uart0/"
            for name, data in {"phandle": b"abcd", "pins": b"PB9\0PB10\0", "function": b"uart0\0"}.items():
                files[group + name] = data
            for name, data in files.items():
                path = dt / name.lstrip("/")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            device = root / "class/tty/ttyS0/device"
            (device/"driver").mkdir(parents=True)
            (device/"of_node").symlink_to(dt / hats.UART.lstrip("/"))
            cmd = root / "cmdline"
            cmd.write_text("console=tty1 " + hats.MASK)
            with patch("a733_hats.subprocess.run", return_value=SimpleNamespace(stdout="masked-runtime")), \
                    patch("h616_uart.busy", return_value="") as busy:
                self.assertIn("/dev/ttyS0", hats.gnss_ready(root, cmd))
                busy.return_value = "open by PID 1"
                with self.assertRaises(ValueError):
                    hats.gnss_ready(root, cmd)
                busy.return_value = ""
                cmd.write_text("earlycon " + hats.MASK)
                with self.assertRaises(ValueError):
                    hats.gnss_ready(root, cmd)


if __name__ == "__main__":
    unittest.main()
