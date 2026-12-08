"""Prepare a detached, credential-free candidate worktree; never start a server.

Rollback at this stage is simply continuing to use untouched 8013.
This does not promote a release or authorize a production restart.
"""
import argparse
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path

SOURCE = Path("/workspaces/dsa-preview-8013")
CANDIDATE = Path("/workspaces/dsa-preview-8014")
BASE = "ee6f36adbcebc97db5b78bd1f0c3deee03dcf28f"
FROZEN = "b7e34188c6dd1c0979bfbeaedfe3a69667a52068"


def snapshot_module():
    spec = importlib.util.spec_from_file_location(
        "preview_release_snapshot",Path(__file__).with_name("preview-release-snapshot.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def git(*args):
    return subprocess.check_output(["git","-C",str(SOURCE),*args],text=True).strip()


def stage_data(root, snapshot, revision):
    """Only called for a fresh candidate; no original credentials or env copied."""
    m = snapshot_module()
    manifest = m.verify_snapshot(snapshot)
    runtime = root/".preview-runtime"
    m.require(not runtime.exists() and not runtime.is_symlink(), "Existing candidate runtime")
    m.require(not (root/".env").exists() and not (root/".env").is_symlink(), "Unexpected env")
    reports = root/"reports"
    m.require(not reports.is_symlink(), "Unsafe report directory")
    runtime.mkdir(mode=0o700)
    for name in ("data","logs","home","cache","screening"):
        (runtime/name).mkdir(mode=0o700)
    b = m.load_report_backup()
    reports.mkdir(exist_ok=True)
    hashes = b.restore(snapshot/"research-reports.zip",reports)
    m.require(hashes==manifest["report_sha256"], "Candidate reports differ")
    for name in m.DATABASES:
        m.sqlite_snapshot(snapshot/name,runtime/"data"/name)
    # A release candidate never inherits live credentials, notifications or jobs.
    env = [
        f"DATABASE_PATH={runtime}/data/stock_analysis.db",
        f"LOG_DIR={runtime}/logs",
        f"SCREENING_DATA_DIR={runtime}/screening",
        "SCREENING_ENABLED=true","WEBUI_ENABLED=true","ADMIN_AUTH_ENABLED=true",
        "SCHEDULE_ENABLED=false","SCHEDULE_RUN_IMMEDIATELY=false","BOT_ENABLED=false",
        "NEWS_INTEL_AUTO_FETCH_ENABLED=false","STOCK_INDEX_REMOTE_UPDATE_ENABLED=false",
        "PORTFOLIO_FX_UPDATE_ENABLED=false","AGENT_EVENT_MONITOR_ENABLED=false",
        "AGENT_MEMORY_ENABLED=false","DSA_HKEX_DISCOVERY_ENABLED=false",
        "DSA_NAME_RESOLVER_REMOTE_ENABLED=false","CORS_ALLOW_ALL=false",
        "TRUST_X_FORWARDED_FOR=false","DSA_PILOT_AI_ENABLED=false","DSA_PILOT_AI_STOP=true",
    ]
    (runtime/"preview.env").write_text("\n".join(env)+"\n")
    (runtime/"data"/"pilot-ai.stop").touch(mode=0o600)
    (runtime/"candidate-manifest.json").write_text(json.dumps({
        "revision":revision,"report_sha256":hashes,"server_started":False,
        "release_approved":False,"cross_database_atomic":False},sort_keys=True))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target")
    parser.add_argument("snapshot",type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    m=snapshot_module()
    m.require(re.fullmatch(r"[a-f0-9]{40}",args.target), "Exact target required")
    m.require(Path.cwd().resolve()==SOURCE and git("rev-parse","HEAD")==BASE,"Wrong source revision")
    m.require(not CANDIDATE.exists() and not CANDIDATE.is_symlink(),"Candidate already exists")
    m.require(not args.snapshot.resolve().is_relative_to(SOURCE),"Snapshot must be outside 8013")
    m.verify_snapshot(args.snapshot)
    git("merge-base","--is-ancestor",BASE,args.target)
    git("merge-base","--is-ancestor",args.target,"origin/screening-webui-v2.1")
    git("diff","--exit-code",FROZEN,args.target,"--","tools/shortline/","reports/","strategies/","src/services/screening/strategies/")
    git("worktree","add","--detach",str(CANDIDATE),args.target)
    # On failure retain the candidate for inspection; never delete/overwrite data.
    stage_data(CANDIDATE,args.snapshot,args.target)
    print("CANDIDATE_STAGED_NOT_STARTED; 8013 UNCHANGED")


if __name__=="__main__":
    main()
