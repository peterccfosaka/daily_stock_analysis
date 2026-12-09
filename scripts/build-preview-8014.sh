#!/usr/bin/env bash
set -euo pipefail
umask 077
ROOT=/workspaces/dsa-preview-8014
cd "$ROOT"
[[ $# == 1 && "$1" =~ ^[a-f0-9]{40}$ ]]
REV="$1"
[[ "$(git rev-parse HEAD)" == "$REV" ]]
if git symbolic-ref -q HEAD >/dev/null; then exit 1; fi
git diff --exit-code HEAD -- src api tools strategies apps scripts requirements.txt
git diff --exit-code b7e34188c6dd1c0979bfbeaedfe3a69667a52068 HEAD -- tools/shortline/ reports/ strategies/ src/services/screening/strategies/
RUNTIME="$ROOT/.preview-runtime"
[[ -d "$RUNTIME" && ! -L "$RUNTIME" && ! -e .env && ! -L .env ]]
for p in data logs home cache screening; do [[ -d "$RUNTIME/$p" && ! -L "$RUNTIME/$p" ]]; done
[[ -f "$RUNTIME/preview.env" && ! -L "$RUNTIME/preview.env" && ! -L "$RUNTIME/build.lock" ]]
exec 9>"$RUNTIME/build.lock"
flock -n 9 || { echo "Candidate already building or running"; exit 1; }
clean=(env -i "PATH=$PATH" "HOME=$RUNTIME/home" "XDG_CACHE_HOME=$RUNTIME/cache" "ENV_FILE=$RUNTIME/preview.env" "PYTHONNOUSERSITE=1" "DSA_RUNTIME_SCHEDULER_SUPPRESS_START=true" "DSA_CLI_SCHEDULER_OWNS_SCHEDULE=true" "LITELLM_LOCAL_MODEL_COST_MAP=True" "DSA_PILOT_AI_STOP=true")
"${clean[@]}" python3 - <<'PY'
import shutil,socket
with socket.socket() as s:
    s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    s.bind(("0.0.0.0",8014))
assert shutil.disk_usage(".").free >= 3*1024**3, "Need at least 3 GiB free; no automatic upgrade"
PY
[[ ! -e .venv-preview && ! -L .venv-preview && ! -L static && ! -L apps/dsa-web/node_modules ]]
"${clean[@]}" python3 -m venv .venv-preview
PY="$ROOT/.venv-preview/bin/python"
"${clean[@]}" "$PY" -m pip install -r requirements.txt pytest pytest-asyncio anyio scipy scikit-learn
"${clean[@]}" "$PY" -m pip check
"${clean[@]}" env DSA_PILOT_AI_STOP=false "$PY" -m pytest tests/test_shortline_provider_budget.py tests/test_shortline_provider_http.py tests/test_shortline_news_quality.py tests/test_shortline_ai_report.py tests/test_shortline_ai_worker.py tests/test_shortline_ai_store.py tests/test_shortline_ai_history.py tests/test_shortline_issuer_aliases.py tests/test_shortline_ai_readiness.py tests/test_shortline_provider_probe.py tests/test_research_report_backup.py tests/test_preview_release_snapshot.py -q --tb=short
(
 cd apps/dsa-web
 "${clean[@]}" npm ci
 "${clean[@]}" npm test
 "${clean[@]}" env "DSA_WEB_REVISION=$REV" npm run build
)
echo "Candidate only: keep port 8014 PRIVATE. Existing 8013 is not stopped."
exec "${clean[@]}" env "PYTHONPATH=$ROOT" "$PY" scripts/launch-preview-8014.py "$REV"
