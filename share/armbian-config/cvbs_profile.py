"""Manage H618 HDMI/PAL/NTSC profiles for the next Armbian boot."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from cvbs_tree import Tree, verify_base, verify_profile

BASE = "allwinner/sun50i-h618-orangepi-zero2w.dtb"
OVERLAY = "opi-zero2w-cvbs"
PREVIOUS = "opi_cvbs_previous"
PROFILES = ("hdmi", "pal", "ntsc")
VIDEO = "video=Composite-1:"


def ensure(condition, message):
    if not condition:
        raise ValueError(message)


def config(text):
    values = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        ensure(sep and re.fullmatch(r"[A-Za-z0-9_]+", key) and key not in values,
               "Invalid or duplicate Armbian boot variable")
        values[key] = value
    return values


def assign(text, key, value):
    if re.search(rf"^{key}=", text, re.M):
        if value is None:
            return re.sub(rf"^{key}=.*(?:\n|$)", "", text, flags=re.M)
        return re.sub(rf"^{key}=.*$", lambda m: f"{key}={value}", text, flags=re.M)
    if value is None:
        return text
    return text + ("" if not text or text.endswith("\n") else "\n") + f"{key}={value}\n"


def selection(env):
    count = env.get("user_overlays", "").split().count(OVERLAY)
    if not count:
        return "hdmi"
    args = [x for x in env.get("extraargs", "").split() if x.startswith(VIDEO)]
    ensure(count == 1 and len(args) == 1 and args[0][len(VIDEO):] in ("NTSC", "PAL"),
           "Incomplete managed CVBS selection in armbianEnv.txt")
    return args[0][len(VIDEO):].lower()


def edited(text, target, *, undo=False, retire=False):
    env = config(text)
    current = selection(env)
    previous = env.get(PREVIOUS)
    ensure(previous is None or previous in PROFILES, "Invalid previous video profile")
    if undo:
        ensure(previous is not None, "No previous video profile")
        target = previous
    ensure(target in PROFILES, "Unknown video profile")
    if current == target:
        return assign(text, PREVIOUS, None) if retire else text
    users = [n for n in env.get("user_overlays", "").split() if n != OVERLAY]
    if target != "hdmi":
        args = env.get("extraargs", "").split()
        if current != "hdmi":
            args.remove(VIDEO + current.upper())
        ensure(not any(arg.startswith(VIDEO) for arg in args + env.get("extraboardargs", "").split()),
               "An independent Composite video argument is already set")
        users.append(OVERLAY)
    text = assign(text, "user_overlays", " ".join(users) or None)
    # Preserve unrelated boot arguments including their quoting and spacing.
    raw = env.get("extraargs", "")
    if current != "hdmi":
        raw = re.sub(r"(?<!\S)" + re.escape(VIDEO + current.upper()) + r"(?!\S)", "", raw).rstrip()
    if target != "hdmi":
        raw = (raw.rstrip() + " " + VIDEO + target.upper()).lstrip()
    text = assign(text, "extraargs", raw if raw else None)
    return assign(text, PREVIOUS, None if undo or retire else current)


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def supported(root):
    marker = root / "opi-zero2w-cvbs.json"
    overlay = root / "overlay-user" / (OVERLAY + ".dtbo")
    if not marker.is_file() or marker.is_symlink() or not overlay.is_file() or overlay.is_symlink():
        return False
    hashes = json.loads(marker.read_text())
    return (hashes["Image"] == checksum(root/"Image") and hashes["dtbo"] == checksum(overlay))


def validate(root, text):
    env = config(text)
    choice = selection(env)
    ensure(env.get("fdtfile", BASE) == BASE and env.get("overlay_prefix") == "sun50i-h616",
           "Expected the Zero 2W Armbian boot tree")
    script = (root/"boot.scr").read_bytes()
    ensure(not (root/"extlinux/extlinux.conf").exists() and all(marker in script for marker in
           (b"armbianEnv.txt", b"overlay-user/${overlay_file}.dtbo", b"${extraargs}")),
           "Unrecognized boot script for user overlays and DRM arguments")
    ensure(not any(k.startswith(("param_", "fdtfile_")) or k in ("overlaydir","overlay_path","fdt_overlays") for k in env),
           "Cannot validate custom DT fixups")
    if choice != "hdmi":
        ensure(supported(root), "Install the matching combined PWM + CVBS kernel and overlay")
    blobs = []
    base = root/"dtb"/BASE
    for key in ("overlays", "user_overlays"):
        for name in env.get(key, "").split():
            ensure(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name), "Invalid DT overlay name")
            blob = (base.parent/"overlay"/f"sun50i-h616-{name}.dtbo" if key == "overlays"
                    else root/"overlay-user"/(name+".dtbo"))
            ensure(blob.is_file(), f"Missing overlay {name}")
            blobs.append(blob)
    with tempfile.TemporaryDirectory() as temp:
        dt = base
        if blobs:
            dt = Path(temp)/"candidate.dtb"
            subprocess.run(["fdtoverlay","-i",base,"-o",dt,*blobs], check=True)
        if choice == "hdmi":
            verify_base(Tree(dt))
        else:
            verify_profile(Tree(dt))
            others = [p for p in blobs if p != root/"overlay-user"/(OVERLAY+".dtbo")]
            origin = base
            if others:
                origin = Path(temp)/"without-cvbs.dtb"
                subprocess.run(["fdtoverlay","-i",base,"-o",origin,*others], check=True)
            verify_base(Tree(origin))


def write_env(path, text):
    original = path.stat()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as stream:
        name = Path(stream.name)
        try:
            os.fchown(stream.fileno(),original.st_uid,original.st_gid)
            os.fchmod(stream.fileno(),original.st_mode & 0o777)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(name, path)
        finally:
            name.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def live(drm):
    from drm_tv import standard
    connectors = sorted(p.name.split("-", 1)[1] for p in drm.glob("card*-*") if (p/"connector_id").is_file())
    standards = {}
    for p in drm.glob("card*-Composite-*"):
        try:
            standards[p.name] = standard(Path("/dev/dri")/p.name.partition("-")[0], int((p/"connector_id").read_text()))
        except (ValueError, OSError):
            standards[p.name] = None
    return {"connectors": connectors, "composite_present": bool(standards), "tv_standards": standards}


def manage(action, target=None, *, root=Path("/boot"), drm=Path("/sys/class/drm")):
    path = root/"armbianEnv.txt"
    ensure(path.is_file() and not path.is_symlink(), "Missing regular armbianEnv.txt")
    if action == "status":
        env = config(path.read_text())
        return dict(live(drm), selected=selection(env), previous=env.get(PREVIOUS), kernel_ready=supported(root))
    # Same lock as the overlay manager and BUS002.
    fd = os.open(str(path)+".overlay.lock", os.O_WRONLY | os.O_NOFOLLOW | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        before = path.read_text()
        after = edited(before, "hdmi" if action == "retire" else target, undo=action=="undo", retire=action=="retire")
        if action != "retire":
            validate(root, after)
        if after != before:
            write_env(path, after)
        return {"selected":selection(config(after)), "changed":before != after}
    finally:
        os.close(fd)


if __name__ == "__main__":
    import sys
    if sys.argv[1:] != ["retire"]:
        sys.exit("Expected retire")
    manage("retire")
