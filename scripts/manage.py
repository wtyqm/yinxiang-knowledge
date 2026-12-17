"""Compare and switch installed code between explicit local Git revisions."""
import argparse
import contextlib
import io
import msvcrt
from pathlib import Path
import re
import sqlite3
import subprocess
import uuid

ROOT = Path(__file__).resolve().parents[1]
INSTALL = Path.home() / ".codex/yinxiang-auto-backup/knowledge"
DATA = Path.home() / "Documents/Codex/.yinxiang-auto-backup/knowledge"
REQUIRED = {"agent.py", "base.py", "kb.py", "bridge.ps1", "knowledge.ps1", "dashboard.py"}
SOURCE = re.compile(r"[a-zA-Z0-9_-]+\.(?:py|ps1|js|cjs|css|html)|(?:guide-|validation-)?schema\.json|knowledge-guide\.md|validation-prompt\.txt")


def managed(name):
    return name.lower() != "original-backup.ps1" and SOURCE.fullmatch(name)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def snapshot(revision):
    commit = git("rev-parse", "--verify", "--end-of-options",
                 revision + "^{commit}").decode().strip()
    # Read raw blobs. Exporting the subtree loses the parent .gitattributes
    # and can convert LF to CRLF under core.autocrlf on Windows.
    objects = []
    for line in git("ls-tree", commit + ":src").decode().splitlines():
        mode, kind, oid, name = line.split(maxsplit=3)
        if mode not in ("100644", "100755") or kind != "blob" or not managed(name):
            raise ValueError(f"Not a deployable source file: {name}")
        objects.append((oid, name))
    batch = "".join(oid + "\n" for oid, _ in objects).encode()
    stream = io.BytesIO(subprocess.check_output(
        ["git", "-C", str(ROOT), "cat-file", "--batch"], input=batch))
    files = {}
    for expected, name in objects:
        oid, kind, size = stream.readline().decode().split()
        data = stream.read(int(size))
        if oid != expected or kind != "blob" or stream.read(1) != b"\n":
            raise ValueError(f"Bad Git response for {name}")
        if name.endswith(".py"):
            compile(data, name, "exec")
        files[name] = data
    if not REQUIRED <= files.keys() or len(set(map(str.lower, files))) != len(files):
        raise ValueError("Missing entry point or duplicate Windows filename")
    return commit, files


def installed(folder):
    result = {}
    for path in folder.iterdir():
        if managed(path.name):
            if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
                raise ValueError(f"Unexpected file type: {path.name}")
            result[path.name] = path.read_bytes()
    return result


def differences(old, new):
    return sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))


def write(path, content):
    scratch = path.with_name(path.name + "." + uuid.uuid4().hex)
    if content is None:
        # Retire only a verified, previously tracked file. Preserve its contents.
        path.rename(scratch.with_suffix(scratch.suffix + ".archived"))
        return
    tmp = scratch.with_suffix(scratch.suffix + ".tmp")
    with tmp.open("xb") as out:
        out.write(content)
    tmp.replace(path)


def switch(folder, before, after):
    drift = differences(installed(folder), before)
    if drift:
        raise RuntimeError("Installation differs from --from: " + ", ".join(drift))
    changed = differences(before, after)
    if len(set(map(str.lower, before.keys() | after.keys()))) != len(before.keys() | after.keys()):
        raise ValueError("Case-only renames are not supported")
    done = []
    try:
        for name in changed:
            write(folder / name, after.get(name))
            done.append(name)
        if installed(folder) != after:
            raise RuntimeError("Readback failed")
    except BaseException:
        for name in reversed(done):
            write(folder / name, before.get(name))
        if installed(folder) != before:
            raise RuntimeError("Recovery incomplete, inspect the installation")
        raise
    return len(done)


@contextlib.contextmanager
def idle(data):
    with contextlib.ExitStack() as stack:
        for name in ("worker.lock", "guides.lock", "diagnostics/viewer.lock"):
            handle = stack.enter_context((data / name).open("a+b"))
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError(f"Busy: {name}") from exc
        uri = (data / "knowledge.sqlite").resolve(strict=True).as_uri() + "?mode=ro"
        with contextlib.closing(sqlite3.connect(uri, uri=True)) as db:
            if db.execute("select 1 from guide_runs where end is null").fetchone():
                raise RuntimeError("Unfinished guide run")
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "deploy", "rollback"))
    parser.add_argument("--from", dest="previous")
    parser.add_argument("--to")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.action == "check" and (args.apply or args.previous):
        parser.error("check accepts only --to")
    if args.action != "check" and not args.previous:
        parser.error("specify the currently installed revision with --from")
    if args.action == "rollback" and not args.to:
        parser.error("specify the previous revision with --to")
    if INSTALL.is_symlink() or INSTALL.is_junction():
        raise RuntimeError("Unexpected installation link")
    folder = INSTALL.resolve(strict=True)
    target, after = snapshot(args.to or "HEAD")
    actual = installed(folder)
    changed = differences(actual, after)
    print(f"{folder} -> {target} ({len(after)} files, {len(changed)} differences)")
    for name in changed:
        print("+" if name not in actual else "-" if name not in after else "M", name)
    dirty = git("status", "--porcelain", "--", "src")
    if dirty:
        print("Uncommitted src changes are not included.")
    if args.action == "check":
        return int(bool(changed or dirty))
    previous, before = snapshot(args.previous)
    print("Expected installation:", previous)
    if actual != before:
        raise RuntimeError("Unknown installed version. Check --from and local edits.")
    if not args.apply or not changed:
        print("No writes.")
        return 0
    if dirty:
        raise RuntimeError("Commit or resolve src changes first")
    with idle(DATA.resolve(strict=True)):
        count = switch(folder, before, after)
    print(f"Verified {count} changes. Restart affected resident processes separately.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
