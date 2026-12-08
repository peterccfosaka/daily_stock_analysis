import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

SCRIPTS=Path(__file__).resolve().parents[1]/"scripts"


def load(name):
    spec=importlib.util.spec_from_file_location(name,SCRIPTS/(name+".py"))
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def preview(tmp_path):
    m=load("preview-release-snapshot")
    b=m.load_report_backup()
    root=tmp_path/"8013"
    reports=root/"reports"
    reports.mkdir(parents=True)
    runtime=root/".preview-runtime"
    data=runtime/"data"
    data.mkdir(parents=True)
    hashes={}
    for market in ("hk","us"):
        for key,(suffix,kind) in b.REPORTS.items():
            if market=="us" and key in ("quality","overlay","portfolio_refresh"):
                continue
            p=reports/f"{market}_{suffix}_v21.json"
            case={"metrics":{}}
            p.write_text(json.dumps(dict(kind=kind,market=market,
                daily=[dict(date="2026-01-02",nav=100,cash=100,market_value=0,drawdown=0)],
                by_strategy={},patches=[],quarantined=[],scenarios={},baseline=case,adaptive=case)))
            hashes[p.name]=m.sha(p)
    baseline=runtime/"frontend-backup-original"
    baseline.mkdir()
    (baseline/"reports.sha256.json").write_text(json.dumps(hashes))
    for name in m.DATABASES:
        with closing(sqlite3.connect(data/name)) as db, db:
            db.execute("CREATE TABLE sample(value TEXT)")
            db.execute("INSERT INTO sample VALUES ('original')")
    (runtime/"preview.env").write_text("GEMINI_API_KEY=fixture-not-copied")
    (data/".session_secret").write_text("fixture-not-copied")
    private=tmp_path/"private"
    private.mkdir(mode=0o700)
    return m,root,private/"release",hashes


def test_snapshot_and_candidate_preserve_original(preview,tmp_path):
    m,root,destination,hashes=preview
    before={p:p.read_bytes() for p in root.rglob("*") if p.is_file()}
    manifest=m.snapshot(root,destination)
    assert m.verify_snapshot(destination)==manifest
    assert manifest["report_sha256"]==hashes
    assert manifest["cross_database_atomic"] is False
    candidate=tmp_path/"8014"
    candidate.mkdir()
    stage=load("prepare-preview-8014")
    stage.stage_data(candidate,destination,"a"*40)
    runtime=candidate/".preview-runtime"
    assert "DSA_PILOT_AI_STOP=true" in (runtime/"preview.env").read_text()
    assert "fixture-not-copied" not in (runtime/"preview.env").read_text()
    assert not (runtime/"data"/".session_secret").exists()
    assert (runtime/"data"/"pilot-ai.stop").is_file()
    assert json.loads((runtime/"candidate-manifest.json").read_text())["server_started"] is False
    assert all(m.sha(candidate/"reports"/n)==h for n,h in hashes.items())
    with closing(sqlite3.connect(runtime/"data"/m.DATABASES[0])) as db, db:
        db.execute("UPDATE sample SET value='candidate'")
    assert all(p.read_bytes()==content for p,content in before.items())
    assert m.verify_snapshot(destination)==manifest
    with pytest.raises(ValueError,match="Existing candidate runtime"):
        stage.stage_data(candidate,destination,"a"*40)


def test_report_changed_from_original_refused(preview):
    m,root,destination,hashes=preview
    p=root/"reports"/next(iter(hashes))
    p.write_bytes(p.read_bytes()+b" ")
    with pytest.raises(ValueError,match="Report hashes differ"):
        m.snapshot(root,destination)
    assert not destination.exists()


def test_missing_db_refused(preview):
    m,root,destination,hashes=preview
    (root/".preview-runtime"/"data"/m.DATABASES[1]).unlink()
    with pytest.raises(ValueError,match="Missing or unsafe database"):
        m.snapshot(root,destination)
    assert not destination.exists()


def test_tampered_snapshot_refused(preview):
    m,root,destination,hashes=preview
    m.snapshot(root,destination)
    p=destination/"research-reports.zip"
    p.write_bytes(p.read_bytes()+b" ")
    with pytest.raises(ValueError,match="Snapshot hash mismatch"):
        m.verify_snapshot(destination)


def test_existing_destination_never_overwritten(preview):
    m,root,destination,hashes=preview
    destination.mkdir()
    (destination/"keep").write_text("original")
    with pytest.raises(ValueError,match="Destination exists"):
        m.snapshot(root,destination)
    assert (destination/"keep").read_text()=="original"


def test_snapshot_refuses_symlink_database(preview,tmp_path):
    m,root,destination,hashes=preview
    p=root/".preview-runtime"/"data"/m.DATABASES[0]
    outside=tmp_path/"outside.db"
    p.rename(outside)
    p.symlink_to(outside)
    with pytest.raises(ValueError,match="Missing or unsafe database"):
        m.snapshot(root,destination)
    assert not destination.exists()
