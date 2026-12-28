"""Create a private, disposable test tree and retain a separate execution journal.

    python3 tools/workbench.py [--with-panels] SOURCE -- python3 -m unittest

Use relative test paths. Absolute commands are executed as supplied. Write reports
to SKILLFORGE_BENCH_EVIDENCE. Only the journal and those reports survive cleanup.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time

if os.name == "posix":
    import fcntl

# Exact historical releases only. Never rewrite the source or guess from a skill name.
LEGACY = {
    "f3a09ff8e0ab6c5cbaf79781c2ddc0cac5d65b9c7c110368a1b0da4ce890704c": "painel_propostas.py",
    "19ff8977644a418f8fa9d098193a718ba2d57e72e20d525d17c892fecfdc3bab": "painel_propostas.py",
    "3ef8f4240cf09f3a130bdf0b8ebd3e5a560333c27dacaae30653dcbf12053b40": "painel_propostas.py",
    "3c793ca40530e8910055789df85e2046334639429f0e329ee924674c971b14f6": "mac_notice.py",
    "7b052d43f2171457eee16fe5fda2f025180eadbcbcf30fab2cfc664212a631dc": "mac_notice.py",
    "9991557ac0e32e3a78ec285ab1956ece4a9c173494f7cf2dd6e2339bba96ac9a": "mac_notice.py",
}
PANELS = set(LEGACY.values())
SKIP = {".git", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache",
        ".defeitos", ".agent-sdk", ".agent-serve", ".state", "dist", "memory"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def environment():
    return dict(os.environ, SKILLFORGE_REHEARSAL="1", SKILLFORGE_PAINEL="off",
                SKILLFORGE_NOTICE="off", SKILLFORGE_SECOND_OPINION="off",
                SKILLFORGE_CONTESTACAO="off", PYTHONDONTWRITEBYTECODE="1")


def _identity(path):
    st = path.lstat()
    return f"skill-forge-workbench-v1 {st.st_dev} {st.st_ino}\n".encode()


def _recover(pool):
    # Only reclaim our own marked directory after both supervisor and child exited.
    if os.name != "posix":
        return
    for path in pool.glob("run-*"):
        try:
            if path.is_symlink() or not path.is_dir():
                continue
            marker = path / ".owner"
            info = marker.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                continue
            with marker.open("rb") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if lock.read(128) == _identity(path) and os.path.samestat(info, marker.lstat()):
                    shutil.rmtree(path)
        except (BlockingIOError, FileNotFoundError, NotADirectoryError):
            continue


class Run:
    def __init__(self, root, log, lock):
        self.root, self.log, self.lock = root, log, lock

    def record(self, **fields):
        with self.log.open("a", encoding="utf-8") as stream:
            print(json.dumps(dict(time=time.time(), **fields), ensure_ascii=False), file=stream)

    def copy(self, source, dest, *, panels=False):
        source, dest = Path(source).resolve(), Path(dest).resolve()
        if self.root not in dest.parents or source in dest.parents or source == dest:
            raise ValueError("Expected a new destination inside this workspace and outside the source")

        def ignore(folder, names):
            return [n for n in names if n in SKIP or (not panels and n in PANELS)
                    or n.endswith((".pyc", ".pyo")) or (Path(folder) / n).is_symlink()]

        def copy_file(src, dst):
            if Path(src).name not in PANELS:
                return shutil.copy2(src, dst)
            data = Path(src).read_bytes()
            signature = digest(data)
            if LEGACY.get(signature) == Path(src).name:
                target = b'"/usr/bin/osascript"'
                if data.count(target) != 1:
                    raise ValueError("Unexpected legacy panel format")
                data = data.replace(target, repr(os.devnull).encode())
                self.record(protected=str(Path(src).relative_to(source)), original=signature)
            Path(dst).write_bytes(data)
            shutil.copystat(src, dst)
            return dst

        self.record(source=str(source), panels=panels)
        shutil.copytree(source, dest, ignore=ignore, copy_function=copy_file)

    def execute(self, args, cwd, *, label):
        opts = {"pass_fds": (self.lock.fileno(),)} if os.name == "posix" else {}
        env = dict(environment(), SKILLFORGE_BENCH_EVIDENCE=str(self.log.parent))
        self.record(starting=label)
        proc = subprocess.run(args, cwd=cwd, env=env, capture_output=True,
                              text=True, errors="replace", **opts)
        self.record(step=label, code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)
        return proc


@contextmanager
def workspace(name, *, evidence=None, pool=None):
    evidence = evidence or Path.home() / ".skillforge" / "bench-evidence"
    evidence.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=name + "-", dir=evidence))
    log = folder / "run.jsonl"
    print(f"Evidence: {log}", file=sys.stderr)
    if pool is None:
        pool = Path(tempfile.gettempdir()).resolve() / ("sf-work-" + str(os.getuid() if os.name == "posix" else "local"))
    pool.mkdir(mode=0o700, exist_ok=True)
    info = pool.lstat()
    if not stat.S_ISDIR(info.st_mode) or (os.name == "posix" and
                                         (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise ValueError("Workspace pool must be private")
    _recover(pool)
    with tempfile.TemporaryDirectory(prefix="run-", dir=pool) as tmp:
        root = Path(tmp).resolve()
        with (root / ".owner").open("xb") as lock:
            if os.name == "posix":
                fcntl.flock(lock, fcntl.LOCK_EX)
            lock.write(_identity(root))
            lock.flush()
            run = Run(root, log, lock)
            run.record(state="start")
            try:
                yield run
            except BaseException as exc:
                run.record(state="interrupted", error=type(exc).__name__, detail=str(exc))
                raise
            else:
                run.record(state="finished")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-panels", action="store_true")
    parser.add_argument("source", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not args.command:
        parser.error("A test command is required")
    with workspace("test") as run:
        target = run.root / "source"
        run.copy(args.source, target, panels=args.with_panels)
        result = run.execute(args.command, target, label="test")
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        return result.returncode


if __name__ == "__main__":
    sys.exit(main())
