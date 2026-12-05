#!/usr/bin/env bash
# Dedicated, credential-free iPad preview. Run from the pinned detached worktree.
set -euo pipefail
umask 077
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
EXPECTED="c4112d84e1b7ffda935945f6e6b51c44f9c2ebe1"
# Accept only the reviewed revision or this script's single-file descendant.
git merge-base --is-ancestor "$EXPECTED" HEAD
git diff --exit-code "$EXPECTED" HEAD -- src api apps tools reports strategies
if git symbolic-ref -q HEAD >/dev/null; then
  echo "Refusing non-detached worktree"; exit 1
fi
if [[ "$(basename "$ROOT")" != dsa-preview-8013 ]]; then
  echo "Refusing unexpected worktree"; exit 1
fi
git diff --quiet && git diff --cached --quiet
PY="$ROOT/.venv-preview/bin/python"
RUNTIME="$ROOT/.preview-runtime"
if [[ -e "$RUNTIME" || -L "$RUNTIME" ]]; then
  echo "Runtime already exists; inspect it before restarting"; exit 1
fi
if [[ -e "$ROOT/.env" || -L "$ROOT/.env" || -L "$ROOT/data" || -L "$ROOT/static" || -L "$ROOT/node_modules" || -L "$ROOT/apps/dsa-web/node_modules" ]]; then
  echo "Unexpected shared configuration or data path"; exit 1
fi
if [[ -e "$ROOT/.venv-preview" || -L "$ROOT/.venv-preview" ]]; then
  echo "Unexpected existing preview venv"; exit 1
fi
python3 - <<'PY'
import shutil, socket
from pathlib import Path
with socket.socket() as s:
    s.bind(("0.0.0.0",8013))
free = shutil.disk_usage(".").free
assert free >= 3*1024**3, "Need at least 3 GiB free; no automatic machine upgrade"
print("PORT_AND_DISK_PREFLIGHT_PASS")
PY
mkdir -m 700 "$RUNTIME" "$RUNTIME/data" "$RUNTIME/logs" "$RUNTIME/home" "$RUNTIME/cache" "$RUNTIME/screening"
ENV="$RUNTIME/preview.env"
cat > "$ENV" <<EOF
DATABASE_PATH=$RUNTIME/data/stock_analysis.db
LOG_DIR=$RUNTIME/logs
SCREENING_DATA_DIR=$RUNTIME/screening
SCREENING_ENABLED=true
WEBUI_ENABLED=true
ADMIN_AUTH_ENABLED=true
SCHEDULE_ENABLED=false
SCHEDULE_RUN_IMMEDIATELY=false
BOT_ENABLED=false
NEWS_INTEL_AUTO_FETCH_ENABLED=false
STOCK_INDEX_REMOTE_UPDATE_ENABLED=false
PORTFOLIO_FX_UPDATE_ENABLED=false
AGENT_EVENT_MONITOR_ENABLED=false
AGENT_MEMORY_ENABLED=false
DSA_HKEX_DISCOVERY_ENABLED=false
CORS_ALLOW_ALL=false
TRUST_X_FORWARDED_FOR=false
EOF
# No inherited API keys, provider tokens, notification credentials or env overrides.
clean=(env -i "PATH=$PATH" "HOME=$RUNTIME/home" "XDG_CACHE_HOME=$RUNTIME/cache" "ENV_FILE=$ENV" "PYTHONNOUSERSITE=1" "DSA_RUNTIME_SCHEDULER_SUPPRESS_START=true" "DSA_CLI_SCHEDULER_OWNS_SCHEDULE=true" "LITELLM_LOCAL_MODEL_COST_MAP=True")
python3 -m venv "$ROOT/.venv-preview"
"${clean[@]}" "$PY" -m pip install -r requirements.txt scipy scikit-learn
(
  cd apps/dsa-web
  "${clean[@]}" npm ci
  "${clean[@]}" npm run build
)
"${clean[@]}" "$PY" - <<'PY'
import os, pathlib, sqlite3
from src.config import get_config
from src.auth import is_auth_enabled
cfg = get_config()
root = pathlib.Path(os.environ["ENV_FILE"]).parent.resolve()
assert pathlib.Path(cfg.database_path).resolve() == root/"data"/"stock_analysis.db"
assert pathlib.Path(cfg.log_dir).resolve() == root/"logs"
assert cfg.screening_enabled and not cfg.schedule_enabled and not cfg.bot_enabled
assert is_auth_enabled()
from src.services.name_to_code_resolver import _AKSHARE_DISK_CACHE_PATH
assert _AKSHARE_DISK_CACHE_PATH.resolve().is_relative_to(pathlib.Path.cwd().resolve())
with sqlite3.connect(cfg.database_path) as db:
    assert db.execute("PRAGMA quick_check").fetchone()[0]=="ok"
print("PREVIEW_CONFIG_AND_SQLITE_PASS")
PY
# Keep foreground, so Ctrl+C stops only this preview. Private port forwarding required.
echo "Preview 8013 starting. Keep Codespaces port visibility PRIVATE."
"${clean[@]}" "$PY" -m uvicorn api.app:app --host 0.0.0.0 --port 8013 --no-proxy-headers
