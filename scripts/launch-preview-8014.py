"""Validate a staged 8014 candidate before a credential-free foreground launch."""
import hashlib
import json
import os
import re
import socket
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

ROOT = Path("/workspaces/dsa-preview-8014")
FROZEN = "b7e34188c6dd1c0979bfbeaedfe3a69667a52068"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def regular(path):
    return path.is_file() and not path.is_symlink()


def validate(root, revision):
    require(re.fullmatch(r"[a-f0-9]{40}",revision), "Exact revision required")
    runtime=root/".preview-runtime"
    require(root.is_dir() and not root.is_symlink(), "Unsafe candidate root")
    require(runtime.is_dir() and not runtime.is_symlink(), "Unsafe candidate runtime")
    for name in ("data","logs","home","cache","screening"):
        p=runtime/name
        require(p.is_dir() and not p.is_symlink(), "Unsafe runtime directory")
    require(not (root/".env").exists() and not (root/".env").is_symlink(), "Unexpected env")
    p=runtime/"candidate-manifest.json"
    require(regular(p) and p.stat().st_size<=65536,"Invalid candidate manifest")
    manifest=json.loads(p.read_text())
    require(manifest["revision"]==revision and manifest["release_approved"] is False,"Revision mismatch")
    env=runtime/"preview.env"
    expected=[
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
    require(regular(env) and env.stat().st_size<=4096 and env.read_text().splitlines()==expected,
            "Unexpected candidate configuration")
    require(regular(runtime/"data"/"pilot-ai.stop"),"Emergency stop missing")
    from src.shortline_research_view import dashboard
    reports=root/"reports"
    require(reports.is_dir() and not reports.is_symlink(),"Unsafe reports")
    actual={}
    for market,count in (("hk",13),("us",10)):
        rows=dashboard(reports,market)["reports"]
        require(len(rows)==count and all(r["state"]=="available" for r in rows.values()),"Invalid reports")
        for row in rows.values():
            p=reports/row["filename"]
            require(regular(p),"Unsafe report")
            actual[p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
    require(len(actual)==23 and actual==manifest["report_sha256"],"Report hashes changed")
    for name in ("stock_analysis.db","shortline_history.sqlite3"):
        p=runtime/"data"/name
        require(regular(p),"Unsafe database")
        with closing(sqlite3.connect(p.absolute().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
            require(db.execute("PRAGMA quick_check").fetchall()==[("ok",)],"Database check failed")
    return runtime


def main():
    import argparse
    import sys
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    args=parser.parse_args()
    require(Path.cwd().resolve()==ROOT,"Wrong candidate directory")
    def git(*args):
        return subprocess.check_output(["git",*args],text=True).strip()
    require(git("rev-parse","HEAD")==args.revision,"Unexpected HEAD")
    require(subprocess.run(["git","symbolic-ref","-q","HEAD"],capture_output=True).returncode==1,"Not detached")
    git("diff","--exit-code","HEAD","--","src","api","tools","strategies","apps","scripts","requirements.txt")
    git("diff","--exit-code",FROZEN,"HEAD","--","tools/shortline/","reports/","strategies/","src/services/screening/strategies/")
    runtime=validate(ROOT,args.revision)
    require(regular(ROOT/"static"/"index.html") and regular(ROOT/"static"/"build-info.json"),"Frontend missing")
    require(not (ROOT/"static").is_symlink(),"Unsafe static directory")
    from src.config import get_config
    from src.auth import is_auth_enabled
    cfg=get_config()
    require(Path(cfg.database_path).resolve()==runtime/"data"/"stock_analysis.db","Wrong database configuration")
    require(Path(cfg.log_dir).resolve()==runtime/"logs","Wrong log configuration")
    require(cfg.screening_enabled and not cfg.schedule_enabled and not cfg.bot_enabled and is_auth_enabled(),"Unsafe effective settings")
    from src.shortline_ai_preflight import provider_preflight
    require(provider_preflight(cfg)=="pilot_emergency_stop","AI stop not effective")
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        sock.bind(("0.0.0.0",8014))
    print("CANDIDATE_PREFLIGHT_PASS; 23 REPORTS; 2 DATABASES; AI BLOCKED",flush=True)
    os.execv(sys.executable,[sys.executable,"-m","uvicorn","api.app:app","--host","0.0.0.0","--port","8014","--no-proxy-headers"])


if __name__=="__main__":
    main()
