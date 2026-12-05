import hashlib
import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("backup_module", Path(__file__).resolve().parents[1] / "scripts/research-report-backup.py")
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)

class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.src = self.root / "reports"
        self.src.mkdir()
        self.dst = self.root / "restored"
        self.dst.mkdir()
        self.archive = self.root / "reports.zip"
        for market in ("hk", "us"):
            for key, (suffix, kind) in b.REPORTS.items():
                if market == "us" and key in ("quality", "overlay", "portfolio_refresh"):
                    continue
                case = {"metrics": {}}
                data = dict(kind=kind,market=market,daily=[dict(date="2026-01-02",nav=100,cash=100,market_value=0,drawdown=0)],by_strategy={},patches=[],quarantined=[],scenarios={},baseline=case,adaptive=case)
                (self.src / f"{market}_{suffix}_v21.json").write_text(json.dumps(data))
        self.name = sorted(b.NAMES)[0]

    def test_round_trip(self):
        (self.src / ".env").write_text("fixture-secret")
        (self.src / "unrelated.db").write_text("fixture-db")
        hashes = b.backup(self.src,self.archive)
        self.assertEqual(len(hashes),23)
        with zipfile.ZipFile(self.archive) as z:
            self.assertEqual(set(z.namelist()), b.NAMES | {b.MANIFEST})
        self.assertEqual(b.restore(self.archive,self.dst),hashes)
        self.assertEqual(b.restore(self.archive,self.dst),hashes)
        self.assertEqual({p.name for p in self.dst.iterdir()},b.NAMES)
        self.assertTrue(all((self.src/n).read_bytes()==(self.dst/n).read_bytes() for n in b.NAMES))

    def test_missing_report(self):
        (self.src/self.name).unlink()
        with self.assertRaises(ValueError):
            b.backup(self.src,self.archive)
        self.assertFalse(self.archive.exists())

    def test_existing_archive(self):
        self.archive.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            b.backup(self.src,self.archive)
        self.assertEqual(self.archive.read_bytes(),b"keep")

    def test_conflicting_destination(self):
        b.backup(self.src,self.archive)
        (self.dst/self.name).write_bytes(b"keep")
        with self.assertRaises(ValueError):
            b.restore(self.archive,self.dst)
        self.assertEqual(list(self.dst.iterdir()),[self.dst/self.name])
        self.assertEqual((self.dst/self.name).read_bytes(),b"keep")

    def test_source_symlink(self):
        p=self.src/self.name
        original=self.root/"outside.json"
        p.rename(original)
        p.symlink_to(original)
        with self.assertRaises((ValueError,OSError)):
            b.backup(self.src,self.archive)

    def test_destination_symlink(self):
        b.backup(self.src,self.archive)
        (self.dst/self.name).symlink_to(self.src/self.name)
        with self.assertRaises((ValueError,OSError)):
            b.restore(self.archive,self.dst)

    def rewrite(self, transform):
        b.backup(self.src,self.archive)
        with zipfile.ZipFile(self.archive) as z:
            items=[(n,z.read(n)) for n in z.namelist()]
        self.archive.unlink()
        with zipfile.ZipFile(self.archive,"w") as z:
            for n,data in transform(items):
                z.writestr(n,data)

    def test_tampered_hash(self):
        self.rewrite(lambda items:[(n,data+b" " if n==self.name else data) for n,data in items])
        with self.assertRaises(ValueError):
            b.restore(self.archive,self.dst)
        self.assertFalse(list(self.dst.iterdir()))

    def test_extra_path(self):
        self.rewrite(lambda items:items+[("../escape",b"x")])
        with self.assertRaises(ValueError):
            b.restore(self.archive,self.dst)
        self.assertFalse((self.root/"escape").exists())

    def test_invalid_report_with_matching_hash(self):
        def transform(items):
            d=dict(items)
            d[self.name]=b"{}"
            m=json.loads(d[b.MANIFEST])
            m["sha256"][self.name]=hashlib.sha256(b"{}").hexdigest()
            d[b.MANIFEST]=json.dumps(m).encode()
            return list(d.items())
        self.rewrite(transform)
        with self.assertRaises(ValueError):
            b.restore(self.archive,self.dst)
        self.assertFalse(list(self.dst.iterdir()))

if __name__=="__main__":
    unittest.main()
