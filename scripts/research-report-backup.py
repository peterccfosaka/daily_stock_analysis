"""Offline backup of the 23 frozen research reports. Never uploads or overwrites."""
import argparse
import hashlib
import json
import os
import stat
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.shortline_research_view import REPORTS, MAX_BYTES, dashboard

NAMES = frozenset(
    f"{market}_{suffix}_v21.json"
    for market in ("hk", "us")
    for key, (suffix, _) in REPORTS.items()
    if market == "hk" or key not in ("quality", "overlay", "portfolio_refresh")
)
MANIFEST = "manifest.json"

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def read_file(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        st = os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_size <= MAX_BYTES, "Unsafe report")
        data = f.read(MAX_BYTES + 1)
        require(len(data) <= MAX_BYTES, "Oversized report")
        return data

def validate(root):
    require(not root.is_symlink() and root.is_dir(), "Unsafe report directory")
    for market, count in (("hk", 13), ("us", 10)):
        rows = dashboard(root, market)["reports"]
        require(len(rows) == count and all(r["state"] == "available" for r in rows.values()),
                "Missing or invalid reports: " + market)

def unpack(archive, root):
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        require(len(entries) == 24 and {e.filename for e in entries} == NAMES | {MANIFEST},
                "Unexpected or duplicate archive members")
        for e in entries:
            require(e.file_size <= MAX_BYTES and not e.is_dir() and
                    not stat.S_ISLNK(e.external_attr >> 16), "Unsafe archive member")
        manifest = json.loads(z.read(MANIFEST))
        require(manifest.get("schema") == 1 and set(manifest["sha256"]) == NAMES,
                "Invalid manifest")
        for name in sorted(NAMES):
            data = z.read(name)
            require(digest(data) == manifest["sha256"][name], "Hash mismatch: " + name)
            (root / name).write_bytes(data)
    validate(root)
    return manifest["sha256"]

def backup(source, archive):
    validate(source)
    require(not archive.exists() and not archive.is_symlink(), "Archive already exists")
    require(archive.parent.is_dir() and not archive.parent.is_symlink(), "Unsafe archive parent")
    with tempfile.TemporaryDirectory(dir=archive.parent) as temp:
        tmp = Path(temp)
        data = {n: read_file(source / n) for n in sorted(NAMES)}
        hashes = {n: digest(b) for n, b in data.items()}
        staged = tmp / "backup.zip"
        with zipfile.ZipFile(staged, "w", zipfile.ZIP_DEFLATED) as z:
            for n, b in data.items():
                z.writestr(n, b)
            z.writestr(MANIFEST, json.dumps({"schema": 1, "sha256": hashes}, sort_keys=True))
        verify_dir = tmp / "verify"
        verify_dir.mkdir()
        unpack(staged, verify_dir)
        staged.chmod(0o600)
        os.link(staged, archive)
    return hashes

def restore(archive, destination):
    require(destination.is_dir() and not destination.is_symlink(), "Unsafe destination")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        root = Path(temp)
        hashes = unpack(archive, root)
        # Preflight every existing target before writing any new file.
        for name, expected in hashes.items():
            p = destination / name
            if p.exists() or p.is_symlink():
                require(digest(read_file(p)) == expected, "Existing report conflict: " + name)
        created = []
        try:
            for name in sorted(NAMES):
                p = destination / name
                if not p.exists():
                    os.link(root / name, p)
                    created.append(p)
            validate(destination)
            require(all(digest(read_file(destination / n)) == h for n, h in hashes.items()),
                    "Restored report hash mismatch")
        except BaseException:
            for p in created:
                p.unlink()
            raise
    return hashes

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "verify", "restore"])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "backup":
        backup(args.reports, args.archive)
    elif args.action == "restore":
        restore(args.archive, args.reports)
    else:
        with tempfile.TemporaryDirectory() as d:
            unpack(args.archive, Path(d))
    print("RESEARCH_REPORTS_" + args.action.upper() + "_PASS 23/23")

if __name__ == "__main__":
    main()
