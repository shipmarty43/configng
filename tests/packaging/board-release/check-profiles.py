"""Run against an extracted /boot from the clean Resolute image and the new DTBO."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/"share/armbian-config"))
import cvbs_profile as profile

def check(boot, overlay):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root/"dtb").symlink_to((boot/"dtb").resolve())
        (root/"overlay-user").mkdir()
        shutil.copy2(overlay, root/"overlay-user"/(profile.OVERLAY+".dtbo"))
        for name in ("armbianEnv.txt","boot.scr"):
            shutil.copy2(boot/name, root/name)
        path = root/"armbianEnv.txt"
        # Preserve independent flags and existing HAT routes throughout.
        for name in ("overlay-user/zero2w-dfr0528.dtbo",):
            if (boot/name).exists(): shutil.copy2(boot/name, root/name)
        text = path.read_text()
        if "extraargs=" not in text: text += 'extraargs=quiet foo="one two"\n'
        path.write_text(text)
        drm = root/"drm"
        drm.mkdir()
        original = profile.config(text)
        def run(action, target=None):
            return profile.manage(action, target, root=root, drm=drm)
        try: run("set","pal")
        except ValueError: pass
        else: raise AssertionError("stock kernel accepted CVBS")
        assert path.read_text() == text
        (root/"Image").write_bytes(b"matching image fixture")
        (root/"opi-zero2w-cvbs.json").write_text(json.dumps({"Image":profile.checksum(root/"Image"),"dtbo":profile.checksum(overlay)}))
        for mode in ("pal","ntsc"):
            run("set",mode)
            assert not run("set",mode)["changed"]
            state=run("status")
            assert state["kernel_ready"] and state["selected"]==mode and not state["composite_present"]
            assert (profile.VIDEO+mode.upper()) in profile.config(path.read_text())["extraargs"].split()
        run("undo"); assert run("status")["selected"]=="pal"
        run("retire"); assert profile.config(path.read_text()) == original
        (root/"Image").write_bytes(b"replaced"); before=path.read_bytes()
        try: run("set","ntsc")
        except ValueError: pass
        else: raise AssertionError("mismatched Image accepted")
        assert path.read_bytes()==before
        print("PASS both TV standards, object absent, stock/tampered Image, one-step undo and HDMI retirement")

if __name__ == "__main__":
    check(*(Path(a).resolve() for a in sys.argv[1:]))
