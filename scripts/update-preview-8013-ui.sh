#!/usr/bin/env bash
# Update only frontend assets of the running isolated preview.
# Run from the existing detached 8013 worktree. No backend restart.
set -euo pipefail
umask 077
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
[[ "$ROOT" == "/workspaces/dsa-preview-8013" ]] || { echo "Wrong preview path"; exit 1; }
[[ $# == 1 && "$1" =~ ^[a-f0-9]{40}$ ]] || { echo "Supply exact tested commit"; exit 1; }
TARGET="$1"
BASE="ee6f36adbcebc97db5b78bd1f0c3deee03dcf28f"
[[ "$(git rev-parse HEAD)" == "$BASE" ]] || { echo "Unexpected runtime revision"; exit 1; }
git merge-base --is-ancestor "$BASE" "$TARGET"
git diff --exit-code "$BASE" "$TARGET" -- src api tools reports strategies requirements.txt
[[ -f static/index.html && -f static/build-info.json && ! -L static && ! -L reports && -f .preview-runtime/preview.env && ! -L .preview-runtime ]] || { echo "Missing preview runtime"; exit 1; }
curl -fsS --max-time 10 http://127.0.0.1:8013/api/health >/dev/null
WORK="$(mktemp -d /workspaces/dsa-ui-build-XXXXXXXX)"
BACKUP="$ROOT/.preview-runtime/frontend-backup-$(date +%Y%m%d-%H%M%S)"
# Serialize updates and roll back on any post-switch failure.
exec 9>"$ROOT/.preview-runtime/frontend-update.lock"
flock -n 9 || { echo "Another update is active"; exit 1; }
SWITCHED=0
finish() {
    rc=$?
    trap - EXIT
    if [[ "$SWITCHED" == 1 && "$rc" != 0 ]]; then
        if cp "$BACKUP/index.html" static/.index.rollback &&
           mv static/.index.rollback static/index.html &&
           cp "$BACKUP/build-info.json" static/.build-info.rollback &&
           mv static/.build-info.rollback static/build-info.json; then
            echo "FRONTEND_ROLLBACK_PASS"
        else
            echo "FRONTEND_ROLLBACK_FAILED: inspect $BACKUP" >&2
        fi
    fi
    echo "Build workspace retained: $WORK"
    exit "$rc"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir -m 700 "$BACKUP"
"$ROOT/.venv-preview/bin/python" - "$ROOT" "$BACKUP" <<'PY'
import hashlib, json, sys, sqlite3
from pathlib import Path
from contextlib import closing
from src.shortline_research_view import dashboard
root, backup = map(Path,sys.argv[1:])
manifest = {}
for market, total in (("hk",13),("us",10)):
    reports = dashboard(root/"reports",market)["reports"]
    assert len(reports)==total and all(x["state"]=="available" for x in reports.values())
    for item in reports.values():
        p=root/"reports"/item["filename"]
        manifest[item["filename"]]=hashlib.sha256(p.read_bytes()).hexdigest()
assert len(manifest)==23
(backup/"reports.sha256.json").write_text(json.dumps(manifest,indent=2))
data_dir=root/".preview-runtime/data"
for p in sorted([*data_dir.glob("*.db"),*data_dir.glob("*.sqlite3")]):
    assert p.is_file() and not p.is_symlink()
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True)) as db:
        assert db.execute("PRAGMA quick_check").fetchone()[0]=="ok"
print("23_REPORTS_AND_DATABASE_PREFLIGHT_PASS")
PY
git worktree add --detach "$WORK/build" "$TARGET"
(
  cd "$WORK/build/apps/dsa-web"
  env -i "PATH=$PATH" "HOME=$WORK" npm ci
  env -i "PATH=$PATH" "HOME=$WORK" "DSA_WEB_REVISION=$TARGET" npm run build
)
[[ -f "$WORK/build/static/index.html" && -f "$WORK/build/static/build-info.json" ]]
# Validate served entry and metadata during integration acceptance.
cp -a static/index.html "$BACKUP/index.html"
cp -a static/build-info.json "$BACKUP/build-info.json"
# Refuse conflicts before copying any assets.
"$ROOT/.venv-preview/bin/python" - "$WORK/build/static" static <<'PY'
import sys
from pathlib import Path
src,dst=map(Path,sys.argv[1:])
assert not any(p.is_symlink() for p in src.rglob("*"))
assert not any(p.is_symlink() for p in dst.rglob("*"))
for p in src.rglob("*"):
    if p.is_file() and p.relative_to(src).as_posix() not in {"index.html","build-info.json"}:
        target=dst/p.relative_to(src)
        assert not target.is_symlink(), f"Symlink conflict: {p.name}"
        if target.exists():
            assert target.is_file() and target.read_bytes()==p.read_bytes(), f"Asset conflict: {p.name}"
PY
# Add assets only after conflict checks; preserve existing browser sessions.
cp -an "$WORK/build/static/." static/
cp "$WORK/build/static/index.html" static/.index.new
cp "$WORK/build/static/build-info.json" static/.build-info.new
SWITCHED=1
mv static/.build-info.new static/build-info.json
mv static/.index.new static/index.html
curl -fsS --max-time 10 http://127.0.0.1:8013/screening >/dev/null
curl -fsS --max-time 10 http://127.0.0.1:8013/api/health >/dev/null
"$ROOT/.venv-preview/bin/python" - "$ROOT" "$BACKUP" <<'PY'
import hashlib,json,sys
from pathlib import Path
root,backup=map(Path,sys.argv[1:])
for name,digest in json.loads((backup/"reports.sha256.json").read_text()).items():
    assert hashlib.sha256((root/"reports"/name).read_bytes()).hexdigest()==digest
print("23_REPORTS_SHA256_UNCHANGED")
PY
SWITCHED=0
echo "FRONTEND_UPDATE_PASS $TARGET"
echo "Backup: $BACKUP"
echo "Backend remains at $BASE"
