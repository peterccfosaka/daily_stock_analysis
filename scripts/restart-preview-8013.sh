#!/usr/bin/env bash
set -euo pipefail
umask 077
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
[[ "$ROOT" == /workspaces/dsa-preview-8013 ]]
[[ "$(git rev-parse HEAD)" == ee6f36adbcebc97db5b78bd1f0c3deee03dcf28f ]]
if git symbolic-ref -q HEAD >/dev/null; then exit 1; fi
git diff --exit-code HEAD -- src api tools strategies apps
RUNTIME="$ROOT/.preview-runtime"
PY="$ROOT/.venv-preview/bin/python"
ENV="$RUNTIME/preview.env"
[[ ! -e .env && ! -L .env && ! -L "$RUNTIME" && ! -L "$ROOT/.venv-preview" && -x "$PY" ]]
for p in data logs home cache screening; do [[ -d "$RUNTIME/$p" && ! -L "$RUNTIME/$p" ]]; done
[[ -f "$ENV" && ! -L "$ENV" && -f static/index.html && ! -L static && ! -L reports ]]
[[ ! -L "$RUNTIME/restart.lock" ]]
exec 9>"$RUNTIME/restart.lock"
flock -n 9 || { echo "Another restart is active"; exit 1; }
clean=(env -i "PATH=$PATH" "HOME=$RUNTIME/home" "XDG_CACHE_HOME=$RUNTIME/cache" "ENV_FILE=$ENV" "PYTHONNOUSERSITE=1" "DSA_RUNTIME_SCHEDULER_SUPPRESS_START=true" "DSA_CLI_SCHEDULER_OWNS_SCHEDULE=true" "LITELLM_LOCAL_MODEL_COST_MAP=True")
"${clean[@]}" "$PY" - <<'PY'
import hashlib,json,socket,sqlite3
from pathlib import Path
from contextlib import closing
root=Path.cwd()
runtime=root/".preview-runtime"
expected=["DATABASE_PATH={runtime}/data/stock_analysis.db","LOG_DIR={runtime}/logs","SCREENING_DATA_DIR={runtime}/screening","SCREENING_ENABLED=true","WEBUI_ENABLED=true","ADMIN_AUTH_ENABLED=true","SCHEDULE_ENABLED=false","SCHEDULE_RUN_IMMEDIATELY=false","BOT_ENABLED=false","NEWS_INTEL_AUTO_FETCH_ENABLED=false","STOCK_INDEX_REMOTE_UPDATE_ENABLED=false","PORTFOLIO_FX_UPDATE_ENABLED=false","AGENT_EVENT_MONITOR_ENABLED=false","AGENT_MEMORY_ENABLED=false","DSA_HKEX_DISCOVERY_ENABLED=false","CORS_ALLOW_ALL=false","TRUST_X_FORWARDED_FOR=false"]
assert (runtime/"preview.env").read_text().splitlines()==[x.format(runtime=runtime) for x in expected], "Unexpected preview configuration"
with socket.socket() as s:
    s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    s.bind(("0.0.0.0",8013))
from src.config import get_config
from src.auth import is_auth_enabled
from src.shortline_research_view import dashboard
cfg=get_config()
assert Path(cfg.database_path).resolve()==runtime/"data/stock_analysis.db"
assert Path(cfg.log_dir).resolve()==runtime/"logs"
assert cfg.screening_enabled and not cfg.schedule_enabled and not cfg.bot_enabled and is_auth_enabled()
for name in ("stock_analysis.db","shortline_history.sqlite3"):
    p=runtime/"data"/name
    assert p.is_file() and not p.is_symlink(), f"Missing or unsafe database: {name}"
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True)) as db:
        assert db.execute("PRAGMA quick_check").fetchone()[0]=="ok"
manifest={}
for market,count in (("hk",13),("us",10)):
    rows=dashboard(root/"reports",market)["reports"]
    assert len(rows)==count and all(r["state"]=="available" for r in rows.values())
    for r in rows.values():
        p=root/"reports"/r["filename"]
        manifest[p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
assert len(manifest)==23
backups=sorted(runtime.glob("frontend-backup-*/reports.sha256.json"))
assert backups and not backups[0].is_symlink() and not backups[0].parent.is_symlink(), "Missing or unsafe manifest"
assert json.loads(backups[0].read_text())==manifest, "Report hashes changed"
print("RESTART_REPORTS_DATABASE_CONFIG_PASS")
PY
echo "Restarting 8013. Keep forwarded port PRIVATE."
exec "${clean[@]}" "$PY" -m uvicorn api.app:app --host 0.0.0.0 --port 8013 --no-proxy-headers
