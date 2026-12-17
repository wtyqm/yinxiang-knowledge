"""Use private synthetic installation and data directories only."""
from unittest.mock import patch
import sqlite3
from contextlib import closing

import base
import manage

root = base.ROOT / "installation"
root.mkdir()
before = {"base.py": b"v=1\r\n", "kb.py": b"v=3\n"}
after = {"base.py": b"v=2\n", "kb.py": b"v=4\n", "extra.js": b"let a=1;"}
for name, data in before.items():
    (root / name).write_bytes(data)
saved = ["original-backup.ps1", "installed.sha256", "intake.enabled", "intake.pause",
         "old.py.archived", "settings.json", "knowledge.sqlite"]
for name in saved:
    (root / name).write_bytes(b"keep")
assert manage.switch(root, before, before) == 0
assert manage.switch(root, before, after) == 3
assert manage.installed(root) == after
assert manage.switch(root, after, before) == 3
assert manage.installed(root) == before

try:
    manage.switch(root, after, before)
except RuntimeError as exc:
    assert "differs" in str(exc)
else:
    raise AssertionError("Missing drift check")

write = manage.write


def fail_last(path, content):
    if path.name == "kb.py":
        raise OSError("simulated failure")
    write(path, content)


with patch.object(manage, "write", fail_last):
    try:
        manage.switch(root, before, after)
    except OSError as exc:
        assert "simulated failure" in str(exc)
    else:
        raise AssertionError("Expected deployment interruption")
assert manage.installed(root) == before
assert all((root / name).read_bytes() == b"keep" for name in saved)

(base.DATA / "diagnostics").mkdir(exist_ok=True)
with closing(sqlite3.connect(base.DATA / "knowledge.sqlite")) as db:
    db.execute("create table guide_runs(end integer)")
    with manage.idle(base.DATA):
        try:
            with manage.idle(base.DATA):
                raise AssertionError("Double lock acquired")
        except RuntimeError as exc:
            assert "Busy" in str(exc)
    db.execute("insert into guide_runs values(null)")
    db.commit()
    try:
        with manage.idle(base.DATA):
            raise AssertionError("Unfinished job not detected")
    except RuntimeError as exc:
        assert "Unfinished" in str(exc)
print("PASS deploy, rollback, drift, interrupted write, exclusions and busy guards")
