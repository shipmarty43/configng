"""Controller selection and read-only status on private OF/sysfs fixtures."""
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "share/armbian-config"))
import usb0_gadget as g


class Controller(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dt = self.root/"tree"
        self.ctl = self.dt/"soc/usb@5100000"
        self.ctl.mkdir(parents=True)
        (self.ctl/"dr_mode").write_bytes(b"peripheral\0")
        (self.ctl/"status").write_bytes(b"okay\0")
        (self.dt/"compatible").write_bytes(b"xunlong,orangepi-zero2w\0allwinner,sun50i-h618\0")
        self.udcs = self.root/"udc"
        self.other = self.dt/"soc/other-controller"
        self.other.mkdir()

    def add(self, name, node):
        device = self.root/"devices"/name
        (device/"child").mkdir(parents=True)
        if node:
            (device/"of_node").symlink_to(node)
        entry = self.udcs/name
        entry.mkdir(parents=True)
        (entry/"device").symlink_to(device/"child")
        return device

    def test_only_usb0_and_nearest_of_node(self):
        self.add("00-other",self.other)
        self.add("01-unknown",None)
        device = self.add("02-usb0",self.ctl)
        self.assertEqual(g.usb0(self.dt,self.udcs),"02-usb0")
        (device/"child/of_node").symlink_to(self.other)
        self.assertIsNone(g.usb0(self.dt,self.udcs))

    def test_ambiguous_or_wrong_board(self):
        self.add("controller-a",self.ctl)
        self.add("controller-b",self.ctl)
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            g.usb0(self.dt,self.udcs)
        (self.dt/"compatible").write_bytes(b"arm,sun60iw2p1\0")
        with self.assertRaisesRegex(ValueError,"Zero 2W"):
            g.usb0(self.dt,self.udcs)

    def test_host_role_keeps_preference_dormant(self):
        self.add("usb0",self.ctl)
        (self.ctl/"dr_mode").write_bytes(b"host\0")
        pref = self.root/"profile"
        pref.write_text("acm+ncm\n")
        with patch.multiple(g, DT=self.dt, UDCS=self.udcs, RUN=self.root/"run", SAVED=pref, GADGET=self.root/"absent"), \
                patch.object(g.subprocess, "run", side_effect=AssertionError("host action")):
            g.apply("restore",None)
            with self.assertRaisesRegex(ValueError, "No peripheral"):
                g.apply("set","ecm")
            self.assertEqual(pref.read_text(),"acm+ncm\n")
            g.apply("set","off")
            self.assertFalse(pref.exists())


if __name__ == "__main__":
    unittest.main()
