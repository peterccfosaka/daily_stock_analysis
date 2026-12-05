"""Fault injection of actual update shell logic in disposable directories.
External git/npm/curl are simulated; real shell, SQLite, file hashes and rollback.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import sqlite3

SCRIPT = Path(__file__).resolve().parents[1]/"scripts/update-preview-8013-ui.sh"
BASE="ee6f36adbcebc97db5b78bd1f0c3deee03dcf28f"

class UpdateFaults(unittest.TestCase):
    def test_scenarios(self):
        for scenario in ("success","compile","collision","web","api","hash","missing","lock"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as d:
                root=Path(d)/"preview"
                root.mkdir()
                binpath=Path(d)/"bin"
                binpath.mkdir()
                for name in ("static","reports",".preview-runtime/data",".venv-preview/bin","src"):
                    (root/name).mkdir(parents=True,exist_ok=True)
                (root/".venv-preview/bin/python").symlink_to(sys.executable)
                (root/"src/__init__.py").touch()
                (root/"src/shortline_research_view.py").write_text("""def dashboard(root, market):
    return {"reports": {str(i):{"filename":f"{market}{i}.json","state":"available" if (root/f"{market}{i}.json").exists() else "missing"} for i in range(13 if market=="hk" else 10)}}
""")
                for m,n in (("hk",13),("us",10)):
                    for i in range(n):
                        (root/f"reports/{m}{i}.json").write_text("{}")
                if scenario=="missing":
                    (root/"reports/hk0.json").unlink()
                for filename,value in (("index.html","old"),("build-info.json","old-info"),("shared.js","same")):
                    (root/"static"/filename).write_text(value)
                envfile=root/".preview-runtime/preview.env"
                envfile.write_text("fixture-only")
                auth=root/".preview-runtime/data/.admin_password_hash"
                auth.write_text("fixture-hash")
                dbpath=root/".preview-runtime/data/stock_analysis.db"
                with sqlite3.connect(dbpath) as db:
                    db.execute("create table history (id int)")
                    db.execute("insert into history values (1)")
                dbbytes=dbpath.read_bytes()
                def fake(name,body):
                    f=binpath/name
                    f.write_text("#!/bin/bash\nset -eu\n"+body)
                    f.chmod(0o700)
                fake("git",f"""case "$1" in
rev-parse) if [[ "$2" == "--show-toplevel" ]]; then echo '{root}'; else echo '{BASE}'; fi ;;
merge-base|diff) exit 0 ;;
worktree) mkdir -p "$3/apps/dsa-web" "$3/static" ;;
esac
""".replace('mkdir -p "$3/apps/dsa-web" "$3/static"','mkdir -p "$4/apps/dsa-web" "$4/static"'))
                # npm is launched with env -i; bake fixture scenario into the stub.
                fake("npm",f"""if [[ "$1" == "run" ]]; then
  [[ "{scenario}" != compile ]] || exit 9
  printf new > ../../static/index.html
  printf new-info > ../../static/build-info.json
  printf {'different' if scenario=='collision' else 'same'} > ../../static/shared.js
  printf asset > ../../static/new.js
fi
""")
                fake("curl",f"""if [[ "$*" == *"/screening"* ]]; then
  [[ "{scenario}" != web ]] || exit 9
  if [[ "{scenario}" == hash ]]; then printf changed > '{root}/reports/hk0.json'; fi
elif [[ "$(cat '{root}/static/index.html')" == new && "{scenario}" == api ]]; then exit 9
fi
""")
                fake("flock", "exit 1\n" if scenario=="lock" else "exit 0\n")
                source=SCRIPT.read_text().replace('"/workspaces/dsa-preview-8013"',f'"{root}"').replace('/workspaces/dsa-ui-build-XXXXXXXX',d+'/build-XXXXXXXX')
                testscript=Path(d)/"update.sh"
                testscript.write_text(source)
                env=dict(os.environ,PATH=str(binpath)+":"+os.environ["PATH"],PYTHONPATH=str(root))
                result=subprocess.run(["bash",str(testscript),"a"*40],cwd=root,env=env,text=True,capture_output=True,timeout=30)
                output=result.stdout+result.stderr
                self.assertEqual(result.returncode==0,scenario=="success",output)
                self.assertEqual((root/"static/index.html").read_text(),"new" if scenario=="success" else "old",output)
                self.assertEqual((root/"static/build-info.json").read_text(),"new-info" if scenario=="success" else "old-info",output)
                self.assertEqual(dbpath.read_bytes(),dbbytes)
                self.assertEqual(envfile.read_text(),"fixture-only")
                self.assertEqual(auth.read_text(),"fixture-hash")
                if scenario in ("web","api","hash"):
                    self.assertIn("FRONTEND_ROLLBACK_PASS",output)
                if scenario=="collision":
                    self.assertFalse((root/"static/new.js").exists())
                if scenario=="success":
                    self.assertIn("23_REPORTS_SHA256_UNCHANGED",output)
                print("UPDATE_FAULT_PASS",scenario,flush=True)

if __name__=="__main__":
    unittest.main()
