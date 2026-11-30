#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build the Zero 2W overlay and check both the stock and merged binary graphs."""
import argparse
import hashlib
import shutil
from pathlib import Path
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1]
STOCK = "4b90c01af0137b2297fb7243f200c5b32c33ce7e9b0e3d15fbde8c9733363758"
import sys
sys.path.insert(0, str(SOURCE.parents[1] / "share/armbian-config"))
from cvbs_tree import TVE, Tree, run, verify_base, verify_profile


def verify_rejections(merged, scratch):
    original, tree = Tree(merged), Tree(scratch)
    for node, prop, fmt, bad, diagnostic in [
        (original.symbol("hdmi"), "status", "s", ["okay"], "both own TV0"),
        (TVE + "/ports/port@0/endpoint", "remote-endpoint", "x", ["0"], "broken remote-endpoint"),
        (original.symbol("tv_trim"), "reg", "x", ["2c", "2"], "wrong reg"),
    ]:
        shutil.copyfile(merged, scratch)
        run("fdtput", "-t", fmt, scratch, node, prop, *bad)
        try:
            verify_profile(tree)
        except ValueError as error:
            if diagnostic not in str(error):
                raise
        else:
            raise ValueError(f"accepted invalid {node}/{prop}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dtb", type=Path, help="unmodified Armbian Zero 2W DTB")
    parser.add_argument("kernel", type=Path, help="kernel source or headers with include/dt-bindings")
    parser.add_argument("--output", type=Path, help="new directory to keep the DTBO and merged DTB")
    args = parser.parse_args()
    digest = hashlib.sha256(args.dtb.read_bytes()).hexdigest()
    print(f"Base SHA-256 {digest} ({'archived image' if digest == STOCK else 'other revision'})")
    verify_base(Tree(args.dtb))
    with tempfile.TemporaryDirectory() as tmp:
        out = args.output or Path(tmp)
        if args.output:
            out.mkdir()
        overlay, merged = out / "zero2w-cvbs.dtbo", out / "zero2w-cvbs.dtb"
        source = run("cpp", "-nostdinc", "-undef", "-x", "assembler-with-cpp", "-P",
                     "-I", args.kernel / "include", SOURCE / "zero2w-cvbs.dts")
        subprocess.run(["dtc", "-@", "-I", "dts", "-O", "dtb", "-o", overlay],
                       input=source, text=True, check=True)
        run("fdtoverlay", "-i", args.dtb, "-o", merged, overlay)
        verify_profile(Tree(merged))
        verify_rejections(merged, Path(tmp) / "invalid.dtb")
        print("PASS: reciprocal mixer/TCON/TVE/DAC0 connector graph, exclusive HDMI,"
              " CCU, resets and SID cells; 3 invalid profiles rejected")


if __name__ == "__main__":
    main()
