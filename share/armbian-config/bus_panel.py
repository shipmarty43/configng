"""Live header inventory and private candidate boot trees for BUS002."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import a733_io
import a733_lcd
import a733_panel
import header_panel as header
import i2c_clocks
import pin_handoff
from dt_clock_overlay import install_blob, tokens
from spi1_radios import BUS, CLIENTS, SHARED, peer_clocks
from spi_devices import MARKER, PARKED, managed, saved_names
from sx1262_spi import selected
from uart_routes import DE_PROP, PIO, cells, enabled, env_content, read_tree, rollback_reordered, strings

LABELS = ("SX1262", "CC1101", "nRF24")
PINS = {(8, 3): (40, "PI3"), (7, 9): (26, "PH9"), (7, 5): (24, "PH5")}
LOCKS = ("opi-radio.lock", "opi-spi1-cs1.lock", "opi-spi1-cs2.lock")


def digest(*parts):
    h = hashlib.sha256()
    for part in parts:
        h.update(len(part).to_bytes(8, "big"))
        h.update(part)
    return h.hexdigest()


def regular(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file: {path.name}")
    return path


def matching_backup(root, before, board):
    journal = "a733-panel" if board == "a733" else "spi1-panel"
    folder = root / f"armbianEnv.txt.{journal}-backups"
    if folder.is_symlink():
        raise ValueError("Unsafe profile backup directory")
    if not folder.exists():
        return None
    current = env_content(before.read_text())
    entries = (p for p in folder.iterdir() if re.fullmatch(r"change\.[A-Za-z0-9]+", p.name)
               and not p.is_symlink() and p.is_dir())
    for p in sorted(entries, key=lambda entry: entry.stat().st_mtime_ns, reverse=True):
        if not all((p / f).is_file() and not (p / f).is_symlink() for f in ("before", "after")):
            continue
        if env_content((p / "after").read_text()) == current:
            return p
        # A prepared but interrupted rename may precede the last committed entry.
        if env_content((p / "before").read_text()) != current:
            break
    return None


def plan_routes(target, catalog, before_text):
    if target in ("state", "undo"):
        return (), ()
    if catalog is header and target == header.SPI_TO_PH:
        return (header.ROUTES["i2c3-ph"], header.ROUTES["i2c4-ph"]), (header.ROUTES["off"],)
    if catalog is header and target == header.UART_TO_PI:
        return (header.ROUTES["i2c0-pi"], header.ROUTES["i2c1-pi"]), (header.RELEASES["uart2"],)
    if catalog is a733_panel and target == a733_panel.SPI3_TO_VIN:
        buses = [catalog.ROUTES[f"a733-{port}-{hz}"] for port, hz in catalog.return_rates(before_text).items()]
        return (catalog.ROUTES["a733-camera-default"], *buses), (catalog.RELEASES["spi3"],)
    route, releases = pin_handoff.selection(target, catalog)
    return (route,), releases


def stage(root, snapshot, work, target, board):
    # The only symlink in the private tree points to the normal kernel DTB directory.
    if (root / "overlay-user").is_symlink() or any(os.path.lexists(root / n) for n in
            ("fixup.scr", "overlay-user/user-fixup.scr", "extlinux/extlinux.conf")):
        raise ValueError("Unsupported custom boot route")
    catalog = a733_panel if board == "a733" else header
    before = work / "before"
    shutil.copyfile(regular(snapshot), before)
    routes, releases = plan_routes(target, catalog, before.read_text())
    shadow = work / "boot"
    shadow.mkdir()
    shutil.copyfile(root / "boot.scr", shadow / "boot.scr")
    (shadow / "dtb").symlink_to((root / "dtb").resolve(strict=True))
    shutil.copyfile(before, shadow / "armbianEnv.txt")
    folder = shadow / "overlay-user"
    folder.mkdir()
    try:
        backup = None if target in (header.SPI_TO_PH, header.UART_TO_PI, a733_panel.SPI3_TO_VIN) else matching_backup(root, before, board)
    except PermissionError:
        if target == "undo":
            raise
        backup = None
    after = work / "after"
    if backup:
        backup_before = regular(backup / "before")
        (work / "undo-key").write_text(digest(backup.name.encode(), backup_before.read_bytes(),
                                              regular(backup / "after").read_bytes()))
    if target == "undo":
        if not backup:
            raise ValueError("No matching profile change to undo")
        rollback_reordered(backup_before, backup / "after", before, after,
                           allowed=("overlays", "user_overlays", PARKED, i2c_clocks.PARKED) if board == "h618" else ("overlays", "user_overlays", a733_io.SPI3_PARKED, *a733_io.I2C_PARKED.values()))
        if before.read_bytes() == (backup / "after").read_bytes():
            shutil.copyfile(backup_before, after)  # Also restore exact ordering/newlines.
    names = set()
    for env in (before, after) if after.exists() else (before,):
        text = env.read_text()
        env_content(text)
        names.update(tokens(text))
        if board == "h618":
            names.update(saved_names(text))
            names.update(name for name, _ in i2c_clocks.parked(text).values())
        else:
            names.update(a733_io.saved_spi3(text).values())
    for step in (*releases, *routes):
        if step.provider and os.path.lexists(root / "overlay-user" / (step.provider + ".dtbo")):
            names.add(step.provider)
    for name in names:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
            raise ValueError("Invalid overlay name")
        src = regular(root / "overlay-user" / (name + ".dtbo"))
        shutil.copyfile(src, folder / src.name)
    seed = before
    for release in releases:
        intermediate = work / f"release-{release.port}.env"
        catalog.edit_release(release, seed, intermediate, folder)
        seed = intermediate
    if board == "h618":
        peer_clocks(saved_names(before.read_text()), folder, parked=True)
        i2c_clocks.validate_parked(before.read_text(), folder)
    # Compose every destination from the same released seed. Only the last
    # environment can be published; base.env strips all destination providers.
    base_seed = seed
    for i, route in enumerate(routes):
        last = i == len(routes) - 1
        base = work / ("base.env" if last else f"base-{i}.env")
        dest = after if last else work / f"route-{i}.env"
        if board == "a733":
            a733_panel.edit(route, base_seed, base, folder, strip=True)
        elif route.group != "SPI1":
            header.edit(header.RELEASES[route.port], base_seed, base, folder)
        catalog.edit(route, seed, dest, folder)
        base_seed, seed = base, dest
    if target == "state":
        shutil.copyfile(before, after)
    if board == "h618":
        peer_clocks(saved_names(after.read_text()), folder, parked=True)
        i2c_clocks.validate_parked(after.read_text(), folder)


def publish(root, work, board):
    active = tokens((work / "after").read_text())
    catalog = a733_panel if board == "a733" else header
    providers = {r.provider for r in catalog.ROUTES.values() if r.provider}
    for provider in providers.intersection(active):
        data = (work / "boot/overlay-user" / (provider + ".dtbo")).read_bytes()
        install_blob(root / "overlay-user", provider, data)


def lock_owner(path):
    try:
        st = path.stat()
        for line in Path("/proc/locks").read_text().splitlines():
            fields = line.split()
            if len(fields) < 6 or fields[1] != "FLOCK":
                continue
            major, minor, inode = fields[5].split(":")
            if (int(major, 16), int(minor, 16), int(inode)) == (
                    os.major(st.st_dev), os.minor(st.st_dev), st.st_ino):
                return f"PID {fields[4]}"
        return "свободна"
    except (OSError, ValueError):
        return "неизвестно"


def live_tree(dt):
    # Read the live OF tree, including non-bus consumers such as GPIO keys.
    # Skip firmware payloads, __symbols__ and other unrelated binary properties.
    props = {"status", "reg", "compatible", "phandle", "spi-max-frequency", MARKER,
             "clock-frequency", "pins", "allwinner,pins", "function", "allwinner,function", "gpio", "gpios",
             "interrupts", "interrupts-extended", "interrupt-parent", "#interrupt-cells",
             "gpio-hog", "spi-cpha", "spi-cpol", "num-cs", "#gpio-cells", "bt_rst_n", "bt_wake", "wlan_regon", DE_PROP}
    tree = {}
    for directory, children, files in os.walk(dt):
        node = Path(directory)
        children[:] = [c for c in children if not c.startswith("__")]
        path = "/" if node == dt else "/" + node.relative_to(dt).as_posix()
        tree[path] = {name: (node / name).read_bytes() for name in files if name in props
                      or name.startswith("pinctrl-")
                      or name.endswith(("-gpios", "-gpio", "_gpio", "_gpios", "_hostwake", "_pwdn"))}
    return tree


def inventory(tree, dt=None, devices=None, locks=None):
    if BUS not in tree:
        return {"profile": "unknown", "rows": []}
    bus_on = enabled(tree, BUS)
    selects = cells(tree[BUS].get("cs-gpios", b""))
    pio = cells(tree.get(PIO, {}).get("phandle", b""))
    active = {p for p, props in tree.items() if p.rpartition("/")[0] == BUS
              and "reg" in props and bus_on and enabled(tree, p)}
    rows = []
    for cs, (child, compat, _) in enumerate(CLIENTS):
        path = f"{BUS}/{child}"
        props = tree.get(path, {})
        if path not in active or compat not in strings(props.get("compatible", b"")) or cells(props["reg"]) != [cs]:
            continue
        ceiling, = cells(props["spi-max-frequency"])
        request = selected(ceiling) if cs == 0 else (
            cells(props[MARKER])[0] if MARKER in props else min(500_000, ceiling))
        spec = selects[4 * cs:4 * cs + 4]
        pin, pad = (PINS.get(tuple(spec[1:3]), (None, None)) if
                    len(spec) == 4 and spec[:1] == pio and spec[3] == 1 else (None, None))
        row = dict(cs=cs, device=LABELS[cs], pin=pin, pad=pad, requested_hz=request, ceiling_hz=ceiling)
        if dt is not None:
            node = dt / path.lstrip("/")
            paths = ["/dev/" + dev.name for dev in devices.glob(f"spidev*.{cs}")
                     if re.fullmatch(r"spidev\d+\.\d+", dev.name)
                     and (dev / "device/of_node").resolve() == node.resolve()]
            row.update(endpoint=paths[0] if len(paths) == 1 else None, lock=lock_owner(locks / LOCKS[cs]))
        rows.append(row)
    profile = "external" if bus_on else "off"
    if len(rows) == len(active):
        if [r["cs"] for r in rows] == [0, 1, 2]:
            profile = "shared"
        elif [r["cs"] for r in rows] == [0]:
            profile = "single"
    return {"profile": profile, "rows": rows}


def describe(work, target, dt, devices, locks, board):
    states, trees = [], []
    for name in ("before", "after"):
        env = (work / name).read_text()
        tree = read_tree(work / (name + ".dtb"))
        trees.append(tree)
        if board == "a733":
            states.append(a733_panel.inventory(tree, saved_rates=a733_io.saved_i2c_hz(a733_io.environment(env))))
            continue
        state = inventory(tree)
        state["pins"] = header.pins(tree)
        state["pi_clocks"] = header.pi_clock_state(tree, env)
        state["parked"] = {str(cs): hz for (_, cs), (_, hz) in managed(saved_names(env)).items()}
        states.append(state)
    current, candidate = states
    changed = (work / "before").read_bytes() != (work / "after").read_bytes()
    revision = digest((work / "before").read_bytes(), (work / "before.dtb").read_bytes(),
                      json.dumps(current, sort_keys=True).encode())
    undo = work / "undo-key"
    undo_token = digest(revision.encode(), undo.read_bytes()) if undo.is_file() else None
    token = digest(revision.encode(), target.encode(), (work / "after").read_bytes(),
                   (work / "after.dtb").read_bytes(), json.dumps(candidate, sort_keys=True).encode())
    live = live_tree(dt)
    if board == "a733":
        live_state = a733_panel.inventory(live, dt, devices)
    else:
        live_state = inventory(live, dt, devices, locks)
        live_state["pins"] = header.pins(live)
        live_state["pi_clocks"] = header.pi_clock_state(live)
    live_state["gpio_known"] = header.gpio_consumers(live_state["pins"], dt, board=board)
    changed_pins = header.changes(current["pins"], candidate["pins"])
    affected = {row["pin"] for row in changed_pins}
    warnings = [f"Вывод {r['pin']} ({r['pad']}) сейчас удерживает GPIO-клиент {r['gpio_consumer']}."
                for r in live_state["pins"] if r["pin"] in affected and r.get("gpio_consumer")]
    alternative = transition = None
    catalog = a733_panel if board == "a733" else header
    before_text = (work / "before").read_text()
    if board == "a733":
        return_rates = a733_panel.return_rates(before_text)
    issues = (a733_panel.conflicts(candidate["pins"]) if board == "a733"
              else header.conflict_messages(candidate["pins"]))
    try:
        if board == "a733":
            after_text = (work/"after").read_text()
            a733_panel.validate_stock_pwm(trees[1], after_text)
            stock = a733_io.environment(after_text).get("overlays", "").split()
            if any(n.removeprefix("sun60i-a733-") == a733_lcd.STOCK for n in stock):
                a733_lcd.validate(trees[1])
        routes, releases = plan_routes(target, catalog, before_text)
        # SPI1 has its own full SPI tree/clock validator.
        mux_routes = [r for r in routes if r.group != "SPI1"]
        if mux_routes:
            base = read_tree(work / "base.dtb")
            for route in mux_routes:
                issues.extend(catalog.route_issues(route, base, *trees))
        if target == header.SPI_TO_PH:
            transition = header.SPI_TO_PH_LABEL
            if changed and (current["profile"] != "shared" or SHARED not in tokens((work/"before").read_text())):
                issues.append("Для перехода требуется выбранный профиль SX1262 + CC1101 + nRF24.")
            if enabled(trees[1], BUS):
                issues.append("Итоговый DTB оставляет SPI1 включённым.")
        elif target == header.UART_TO_PI:
            transition = header.UART_TO_PI_LABEL
            issues.extend(header.uart_to_pi_issues(*trees, (work/"before").read_text(), changed))
        elif target == a733_panel.SPI3_TO_VIN:
            transition = a733_panel.return_label(return_rates)
            issues.extend(a733_panel.spi3_to_vin_issues(*trees, before_text, changed, return_rates))
        elif releases:
            route, = routes
            transition = pin_handoff.transition_label(route, releases)
            owners = pin_handoff.owners_on_route(route, current["pins"], candidate["pins"])
            for release in releases:
                if changed and release.path not in owners:
                    issues.append(f"{release.port}: владелец не занимает выводы запрошенного маршрута.")
                issues.extend(catalog.route_issues(release, trees[1], *trees))
        elif routes and issues:
            route, = routes
            offer = pin_handoff.conflicting_releases(route, current["pins"], candidate["pins"], catalog)
            blockers = [msg for r in offer for msg in header.release_blockers(r, trees[0])] if board == "h618" else []
            if blockers:
                issues.extend(blockers)
            elif offer:
                alternative = {"id": "+".join([target, *(r.port for r in offer)]),
                               "label": pin_handoff.transition_label(route, offer)}
    except (ValueError, KeyError) as exc:
        issues.append(str(exc))
    failure = work / "validation-error"
    if failure.exists() and not issues:
        issues.append(failure.read_text().strip() or "Проверка DTB отклонила конфигурацию.")
    return dict(board="Zero 3W" if board == "a733" else "Zero 2W", live=live_state, current=current, candidate=candidate,
                changed=changed,
                changes=changed_pins, warnings=warnings, issues=issues, alternative=alternative, transition=transition,
                choices=a733_panel.choices(return_rates) if board == "a733" else header.choices(), token=None if issues else token, undo=undo_token)



def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--board", choices=("a733", "h618"), default="h618")
    sub = parser.add_subparsers(dest="op", required=True)
    for cmd, args in (("stage", "root snapshot work target"), ("describe", "work target dt devices locks"),
                      ("publish", "root work")):
        group = sub.add_parser(cmd)
        for arg in args.split():
            group.add_argument(arg, type=str if arg == "target" else Path)
    cmd = sub.add_parser("a733-trees")
    cmd.add_argument("work", type=Path)
    kwargs = vars(parser.parse_args())
    op = kwargs.pop("op")
    if op == "a733-trees":
        a733_panel.compose(kwargs["work"])
    elif op == "describe":
        print(json.dumps(describe(**kwargs), ensure_ascii=False))
    elif op == "stage":
        stage(**kwargs)
    else:
        publish(**kwargs)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
