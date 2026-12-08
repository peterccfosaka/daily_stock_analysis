"""Create a private, verified release snapshot without changing the preview.

The two SQLite backups are individually consistent, not a cross-DB atomic
snapshot. Stop writes before taking a final migration snapshot. The report
ZIP contains research only; the separate database snapshots may be sensitive.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import sqlite3
import stat
import tempfile
import time
from contextlib import closing
from pathlib import Path

DATABASES = ("stock_analysis.db", "shortline_history.sqlite3")
BASE = "ee6f36adbcebc97db5b78bd1f0c3deee03dcf28f"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load_report_backup():
    spec = importlib.util.spec_from_file_location(
        "release_report_backup", Path(__file__).with_name("research-report-backup.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(path):
    require(path.is_file() and not path.is_symlink(), "Unsafe snapshot file")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def sqlite_snapshot(source, destination):
    require(source.is_file() and not source.is_symlink(), "Missing or unsafe database")
    require(not destination.exists() and not destination.is_symlink(), "Snapshot exists")
    deadline = time.monotonic() + 60
    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError("SQLite backup deadline exceeded")
    with closing(sqlite3.connect(source.absolute().as_uri()+"?mode=ro", uri=True, timeout=5)) as src:
        with closing(sqlite3.connect(destination, timeout=5)) as dst:
            src.backup(dst, pages=128, progress=progress, sleep=0.1)
            require(dst.execute("PRAGMA quick_check").fetchall()==[("ok",)], "Invalid database snapshot")
    destination.chmod(0o600)


def baseline_hashes(root):
    runtime = root/".preview-runtime"
    entries = sorted(runtime.glob("frontend-backup-*/reports.sha256.json"))
    require(bool(entries), "Original report manifest missing")
    p = entries[0]
    require(p.is_file() and not p.is_symlink() and not p.parent.is_symlink(),
            "Unsafe original manifest")
    require(p.stat().st_size <= 65536, "Oversized original manifest")
    return json.loads(p.read_text())


def snapshot(root, destination):
    """Publish a new directory only after all snapshot checks succeed."""
    root, destination = Path(root), Path(destination)
    require(root.is_dir() and not root.is_symlink(), "Unsafe source")
    runtime = root/".preview-runtime"
    require(runtime.is_dir() and not runtime.is_symlink(), "Unsafe runtime")
    require((runtime/"data").is_dir() and not (runtime/"data").is_symlink(), "Unsafe data")
    require(not destination.exists() and not destination.is_symlink(), "Destination exists")
    parent = destination.parent
    require(parent.is_dir() and not parent.is_symlink(), "Unsafe destination parent")
    require(stat.S_IMODE(parent.stat().st_mode) & 0o077 == 0, "Backup parent must be private")
    require(not destination.resolve().is_relative_to(root.resolve()), "Backup must be outside source")
    b = load_report_backup()
    expected = baseline_hashes(root)
    require(isinstance(expected, dict) and set(expected)==b.NAMES, "Invalid original manifest")
    # Directory creation is exclusive; a failure leaves no published snapshot.
    destination.mkdir(mode=0o700)
    try:
        with tempfile.TemporaryDirectory(dir=destination) as tmp:
            stage = Path(tmp)
            reports = stage/"research-reports.zip"
            hashes = b.backup(root/"reports", reports)
            require(hashes == expected, "Report hashes differ from original manifest")
            for name in DATABASES:
                sqlite_snapshot(runtime/"data"/name, stage/name)
            require(all(sha(root/"reports"/n)==h for n,h in expected.items()), "Reports changed during snapshot")
            files = {n:sha(stage/n) for n in ("research-reports.zip", *DATABASES)}
            manifest = {"schema":1, "report_count":23, "report_sha256":hashes,
                        "files":files, "cross_database_atomic":False}
            (stage/"release-manifest.json").write_text(json.dumps(manifest,sort_keys=True))
            for n in files:
                os.link(stage/n, destination/n)
            # Manifest last: its existence marks a completed snapshot.
            os.link(stage/"release-manifest.json", destination/"release-manifest.json")
        return manifest
    except BaseException:
        for name in ("research-reports.zip", *DATABASES, "release-manifest.json"):
            p = destination/name
            if p.is_file() and not p.is_symlink():
                p.unlink()
        destination.rmdir()
        raise


def verify_snapshot(path):
    path = Path(path)
    require(path.is_dir() and not path.is_symlink(), "Unsafe snapshot")
    p = path/"release-manifest.json"
    require(p.is_file() and not p.is_symlink() and p.stat().st_size<=65536, "Missing manifest")
    manifest = json.loads(p.read_text())
    require(manifest.get("schema")==1 and manifest.get("report_count")==23
            and manifest.get("cross_database_atomic") is False
            and set(manifest["files"])=={"research-reports.zip", *DATABASES}, "Invalid snapshot manifest")
    require(all(sha(path/n)==h for n,h in manifest["files"].items()), "Snapshot hash mismatch")
    b=load_report_backup()
    with tempfile.TemporaryDirectory() as temp:
        require(b.unpack(path/"research-reports.zip",Path(temp))==manifest["report_sha256"], "Report manifest mismatch")
    for name in DATABASES:
        with closing(sqlite3.connect((path/name).absolute().as_uri()+"?mode=ro",uri=True)) as db:
            require(db.execute("PRAGMA quick_check").fetchall()==[("ok",)], "Invalid database")
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup","verify"])
    parser.add_argument("destination",type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    if args.action=="backup":
        import subprocess
        root=Path("/workspaces/dsa-preview-8013")
        require(Path.cwd().resolve()==root, "Wrong preview worktree")
        require(subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()==BASE, "Unexpected source revision")
        snapshot(root,args.destination)
    verify_snapshot(args.destination)
    print("RELEASE_SNAPSHOT_VERIFIED 23/23 REPORTS; 2 SQLITE DATABASES")


if __name__=="__main__":
    main()
