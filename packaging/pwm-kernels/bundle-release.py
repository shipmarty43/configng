#!/usr/bin/env python3
"""Seal the matched, offline-tested Zero 2W/3W kits and their common version matrix."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def field(path, key):
    return subprocess.check_output(["dpkg-deb","-f",path,key],text=True).strip()

def manifest(kit):
    expected = {}
    for line in (kit/"SHA256SUMS").read_text().splitlines():
        sig, name = line.split("  ",1)
        if name in expected:
            raise ValueError(f"Duplicate manifest entry: {name}")
        expected[name] = sig
    files = {p for p in kit.rglob("*") if p.is_file() and p != kit/"SHA256SUMS"}
    sums = {str(p.relative_to(kit)):sha(p) for p in sorted(files)}
    if sums != expected or any(p.is_symlink() for p in kit.rglob("*")):
        raise ValueError(f"Invalid kit or payload hashes in {kit}")
    return sums

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kits",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("wiringpi_revision")
    args = parser.parse_args()
    if len(args.wiringpi_revision)!=40 or any(c not in "0123456789abcdef" for c in args.wiringpi_revision):
        parser.error("supply the full tested WiringPi commit")
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        dest=Path(tmp)/"release"; dest.mkdir()
        matrix={}; hashes=[]; common=None
        for name, distro in (("zero2w","resolute"),("zero3w","trixie")):
            kit=args.kits/name
            sums=manifest(kit)
            board, kernel, abi, original, updated=(kit/"board.txt").read_text().split()
            if board != "orangepi"+name:
                raise ValueError(f"Wrong board in {name}")
            for folder, version in (("current", updated), ("rollback", original)):
                package, = (kit/folder).glob("*.deb")
                actual = [field(package, k) for k in ("Package","Armbian-Kernel-Version-Family","Version","Architecture")]
                if actual != [kernel,abi,version,"arm64"]:
                    raise ValueError(f"Inconsistent {folder} kernel for {board}")
            dependencies={field(p,"Package"):field(p,"Version") for p in sorted((kit/"support").glob("*.deb"))}
            inputs={}
            for pkg, project, key in (("armbian-config-zero2w","configng","X-Source-Revision"),("opi-board-web","armbian-gui","X-Source-Commit"),("wiringpi-orange-gpio","WiringPi",None)):
                p,=(kit/"support").glob(pkg+"_*.deb")
                rev = field(p,key) if key else args.wiringpi_revision
                if not rev or not dependencies[pkg].endswith(rev[:8]):
                    raise ValueError(f"Unmatched source revision for {pkg}")
                inputs[project]={"revision":rev,"package":pkg,"version":dependencies[pkg],"sha256":sha(p)}
            if common and inputs != common: raise ValueError("The forks differ between board kits")
            common=inputs
            archive=dest/f"{name}-{distro}-arm64.tar"
            def metadata(t):
                t.uid=t.gid=t.mtime=0
                t.uname=t.gname=""
                return t
            with tarfile.open(archive,"w",format=tarfile.GNU_FORMAT) as tar:
                tar.add(kit,arcname=name,filter=metadata)
            digest=sha(archive)
            hashes.append(f"{digest}  {archive.name}")
            matrix[name]=dict(distribution=distro,kernel=kernel,abi=abi,stock=original,updated=updated,
                              archive=archive.name,sha256=digest,bytes=archive.stat().st_size,
                              support=dependencies,payload=sums)
        (dest/"versions.json").write_text(json.dumps(dict(sources=common,boards=matrix),indent=2)+"\n")
        hashes.append(f"{sha(dest/'versions.json')}  versions.json")
        (dest/"SHA256SUMS").write_text("\n".join(hashes)+"\n")
        if args.out.exists():
            raise FileExistsError(args.out)
        dest.rename(args.out)

if __name__ == "__main__":
    main()
