"""Run each scenario with a fresh home and a separate Python interpreter."""
import datetime
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import shutil
import uuid

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
CASES = sorted((ROOT / "tests").glob("*.py"))


def run(case):
    test_dir = ROOT / ".codex_tmp" / f"{datetime.date.today():%Y%m%d}-tests"
    test_dir.mkdir(parents=True, exist_ok=True)
    if not test_dir.resolve().is_relative_to(ROOT):
        raise RuntimeError("Unexpected test directory")
    # Inherit the workspace ACL on Windows, including sandbox access.
    tmp = test_dir / uuid.uuid4().hex
    tmp.mkdir()
    try:
        os.environ["CODEX_YINXIANG_BACKUP_HOME"] = str(tmp)
        os.environ.pop("YX_AUTH_TOKEN", None)
        sys.path[:0] = [str(SRC), str(ROOT / "scripts")]
        import base
        assert base.ROOT == Path(tmp) and base.HERE == SRC
        # Scenarios replace the model and cloud. Fail if either tries to run.
        def deny(event, args):
            if event in ("subprocess.Popen", "socket.connect", "os.system"):
                raise AssertionError(event)
        sys.addaudithook(deny)
        sys.argv = [str(case)]
        runpy.run_path(str(case), run_name="__main__")
    finally:
        if tmp.resolve() == tmp and tmp.parent == test_dir:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    if sys.argv[1:]:
        run(next(c for c in CASES if c.name == sys.argv[1]))
    else:
        sys.path.insert(0, str(ROOT / "scripts"))
        import manage
        if not manage.git("status", "--porcelain", "--", "src"):
            assert manage.snapshot("HEAD")[1] == manage.installed(SRC)
            print("PASS Git and working tree byte equality", flush=True)
        for folder in (SRC, ROOT / "scripts", ROOT / "tests"):
            for file in folder.glob("*.py"):
                compile(file.read_bytes(), str(file), "exec")
        for file in SRC.glob("*.json"):
            json.loads(file.read_text("utf-8-sig"))
        assert CASES
        for case in CASES:
            print(f"== {case.name} ==", flush=True)
            subprocess.run([sys.executable, "-I", "-B", "-X", "utf8",
                            __file__, case.name], check=True)
        print(f"PASS {len(CASES)} isolated suites")
