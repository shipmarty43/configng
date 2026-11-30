# SPDX-License-Identifier: GPL-2.0-only
"""Validation of the H618 HDMI and composite DRM graphs."""
import subprocess

TVE = "/soc/tv-encoder@6520000"
JACK = "/cvbs-connector"


def run(*args):
    return subprocess.check_output(args, text=True).strip()


class Tree:
    def __init__(self, path):
        self.path = path

    def prop(self, node, name, fmt="s"):
        return run("fdtget", "-t", fmt, self.path, node, name).split()

    def cells(self, node, name):
        return [int(value, 16) for value in self.prop(node, name, "x")]

    def symbol(self, name):
        return self.prop("/__symbols__", name)[0]

    def handle(self, node):
        return self.cells(node, "phandle")[0]

    def enabled(self, node):
        props = run("fdtget", "-p", self.path, node).split()
        return "status" not in props or self.prop(node, "status") in (["okay"], ["ok"])

    def link(self, first, second, *, active=True):
        for local, remote in ((first, second), (second, first)):
            if active:
                check(self.enabled(local), f"disabled endpoint {local}")
            check(self.cells(local, "remote-endpoint") == [self.handle(remote)],
                  f"broken remote-endpoint at {local}")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify_base(tree):
    check("xunlong,orangepi-zero2w" in tree.prop("/", "compatible"), "wrong board")
    for label in ("tcon_tv0", "tcon_top", "hdmi"):
        check(tree.enabled(tree.symbol(label)), f"{label} disabled in base")
    check("tv-encoder@6520000" not in run("fdtget", "-l", tree.path, "/soc").split(),
          "base already contains TVE")
    verify_hdmi_links(tree)


def verify_hdmi_links(tree, *, active=True):
    first, second = tree.symbol("tcon_tv0_out_tcon_top"), tree.symbol("tcon_top_hdmi_in_tcon_tv0")
    tree.link(first, second, active=active)
    check(tree.enabled(first) == active and tree.enabled(second) == active, "HDMI branch status")
    tree.link(tree.symbol("tcon_top_hdmi_out_hdmi"), tree.symbol("hdmi_in_tcon_top"))
    tree.link(tree.symbol("hdmi_out_con"), tree.symbol("hdmi_con_in"))


def verify_profile(tree):
    top, tcon, ccu, sid = (tree.symbol(name) for name in ("tcon_top", "tcon_tv0", "ccu", "sid"))
    for node in (TVE, JACK, top, tcon):
        check(tree.enabled(node), f"{node} unavailable")
    check(not tree.enabled(tree.symbol("hdmi")), "HDMI and TVE both own TV0")
    verify_hdmi_links(tree, active=False)
    tree.link(tree.symbol("mixer0_out_tcon_top_mixer0"), tree.symbol("tcon_top_mixer0_in_mixer0"))
    tree.link(tree.symbol("tcon_top_mixer0_out_tcon_tv0"), tree.symbol("tcon_tv0_in_tcon_top_mixer0"))
    tree.link(tcon + "/ports/port@1/endpoint@0", TVE + "/ports/port@0/endpoint")
    tree.link(TVE + "/ports/port@1/endpoint", JACK + "/port/endpoint")
    check(tree.prop(JACK, "compatible") == ["composite-video-connector"], "jack binding")
    check(tree.prop(TVE, "compatible") == ["allwinner,sun50i-h618-tv-encoder"], "TVE binding")
    c = tree.handle(ccu)
    trim = sid + "/nvmem-layout/tv-calibration@2c"
    resources = [
        (TVE, "reg", [0x6520000, 0x100, 0x6524000, 0x3fc]),
        (TVE, "clocks", [c, 124, c, 123, c, 125]),
        (TVE, "resets", [c, 56, c, 57]),
        (TVE, "nvmem-cells", [tree.handle(trim)]),
        (trim, "reg", [0x2c, 4]),
        (sid + "/ephy-calibration@2c", "reg", [0x2c, 2]),
        (top, "clocks", [c, 118, c, 119, c, 123]),
        (top, "assigned-clocks", [c, 123]),
        (top, "assigned-clock-rates", [216000000]),
    ]
    for node, key, expected in resources:
        check(tree.cells(node, key) == expected, f"{node}: wrong {key}")
    for node, key, expected in [
        (TVE, "reg-names", ["top", "encoder"]),
        (TVE, "clock-names", ["top-bus", "tve", "bus"]),
        (TVE, "reset-names", ["top", "encoder"]),
        (TVE, "nvmem-cell-names", ["tvout"]),
        (top, "clock-names", ["bus", "tcon-tv0", "tve0"]),
        (sid + "/nvmem-layout", "compatible", ["fixed-layout"]),
    ]:
        check(tree.prop(node, key) == expected, f"{node}: wrong {key}")
