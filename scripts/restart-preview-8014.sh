#!/usr/bin/env bash
# Restart only an existing, already built candidate. Never rebuild or stop another port.
set -euo pipefail
umask 077
ROOT=/workspaces/dsa-preview-8014
cd "$ROOT"
REV=e5b830b01582c5e6711d6c68ca66ec82628f603f
[[ "$(git rev-parse HEAD)" == "$REV" ]]
if git symbolic-ref -q HEAD >/dev/null; then exit 1; fi
RUNTIME="$ROOT/.preview-runtime"
PY="$ROOT/.venv-preview/bin/python"
[[ -d "$RUNTIME" && ! -L "$RUNTIME" && ! -e .env && ! -L .env ]]
[[ -d .venv-preview && ! -L .venv-preview && -x "$PY" ]]
for p in data logs home cache screening; do [[ -d "$RUNTIME/$p" && ! -L "$RUNTIME/$p" ]]; done
[[ -f "$RUNTIME/preview.env" && ! -L "$RUNTIME/preview.env" && ! -L "$RUNTIME/build.lock" ]]
exec 9>"$RUNTIME/build.lock"
flock -n 9 || { echo "Candidate already building or running"; exit 1; }
# Existing launch script checks exact HEAD, frozen reports, databases, env and free port.
git diff --exit-code HEAD -- src api tools strategies apps scripts requirements.txt
git diff --exit-code HEAD --cached -- src api tools strategies apps scripts requirements.txt
env -i "PATH=$PATH" "HOME=$RUNTIME/home" "XDG_CACHE_HOME=$RUNTIME/cache" "ENV_FILE=$RUNTIME/preview.env" "PYTHONNOUSERSITE=1" "DSA_RUNTIME_SCHEDULER_SUPPRESS_START=true" "DSA_CLI_SCHEDULER_OWNS_SCHEDULE=true" "LITELLM_LOCAL_MODEL_COST_MAP=True" "DSA_PILOT_AI_STOP=true" "PYTHONPATH=$ROOT" "$PY" scripts/launch-preview-8014.py "$REV"
