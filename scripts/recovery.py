"""Hash-checked game changes with a persistent, restartable undo journal."""

import errno
import hashlib
import json
import os
import re
import stat
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

from models import Changes

MISSING = "missing"


def _safe(path):
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Expected absolute path without traversal: {path}")
    for part in (*reversed(path.parents), path):
        if os.name == "nt" and (
            ":" in part.name
            or part.name.endswith((" ", "."))
            or os.path.isreserved(part.name)
            or part.drive.startswith("\\\\")
        ):
            raise ValueError(f"Unsafe Windows path: {path}")
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError(f"Link or reparse point: {part}")
        if not stat.S_ISDIR(info.st_mode) and (not stat.S_ISREG(info.st_mode) or info.st_nlink > 1):
            raise ValueError(f"Unsafe file: {part}")
    return path


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(path: Path) -> str:
    _safe(path)
    try:
        info = path.stat()
    except FileNotFoundError:
        return MISSING
    h = hashlib.sha256()
    if stat.S_ISDIR(info.st_mode):
        for child in sorted(path.iterdir(), key=lambda p: p.name):
            h.update(os.fsencode(child.name) + b"\0" + fingerprint(child).encode() + b"\0")
        return "dir:" + h.hexdigest()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def snapshot(changes: Changes) -> dict[str, str]:
    paths = [*changes.files, *(p for pair in changes.moves for p in pair)]
    return {str(p): fingerprint(p) for p in paths}


def _check(path, expected):
    if fingerprint(path) != expected:
        raise RuntimeError(f"Changed since snapshot: {path}")


@contextmanager
def _lock(state):
    _safe(state).mkdir(parents=True, exist_ok=True)
    with _safe(state / "recovery.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield  # Closing the handle releases the lock, even after process exit.


def _write(path, data, expected=None):
    _safe(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if expected is not None:
            _check(path, expected)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _save(folder, journal, status):
    journal["status"] = status
    _write(folder / "journal.json", json.dumps(journal, indent=2).encode())


def _validate(state, roots, files, moves, dirs):
    targets = [*files, *(p for pair in moves for p in pair)]
    if not targets or len(set(targets)) != len(targets):
        raise ValueError("Empty or overlapping targets")
    for root in roots:
        _safe(root)
    for path in [*targets, *dirs]:
        _safe(path)
        if (
            not any(root in path.parents for root in roots)
            or state in path.parents
            or state == path
            or path in state.parents
        ):
            raise ValueError(f"Outside permitted roots: {path}")
        if any(p in path.parents for p in targets):
            raise ValueError(f"Nested targets: {path}")
    for src, dst in moves:
        if src.parent != dst.parent or not (dst.name == "." + src.name or src.name == "." + dst.name):
            raise ValueError(f"Invalid mod rename: {src} -> {dst}")
    for path in dirs:
        if not any(path in p.parents for p in files):
            raise ValueError(f"Unexpected patch directory: {path}")


def _move(src, dst, digest):
    _check(src, digest)
    _check(dst, MISSING)
    src.rename(dst)


def _undo(state, folder, journal, roots, status):
    files = [Path(s) for s in journal["files"]]
    moves = [(Path(a), Path(b)) for a, b in journal["moves"]]
    dirs = [Path(s) for s in journal["created_dirs"]]
    _validate(state, roots, files, moves, dirs)
    before, after = journal["before"], journal["after"]
    # Preflight *all* inputs and backups before undoing even one operation.
    pending = []
    for index, path in enumerate(files):
        old, new = before[str(path)], after[str(path)]
        current = fingerprint(path)
        if current == old:
            continue
        if current != new or path.is_dir():
            raise RuntimeError(f"Undo blocked by external changes: {path}")
        data = None
        if old != MISSING:
            data = _safe(folder / f"{index}.bak").read_bytes()
            if _digest(data) != old:
                raise RuntimeError(f"Damaged backup: {path}")
        pending.append((path, data, new))
    renames = []
    for src, dst in moves:
        digest = before[str(src)]
        if not digest.startswith("dir:"):
            raise ValueError("Expected directory digest")
        current = fingerprint(src), fingerprint(dst)
        if current == (MISSING, digest):
            renames.append((dst, src, digest))
        elif current != (digest, MISSING):
            raise RuntimeError(f"Undo blocked by external changes: {src}, {dst}")
    for operation in reversed(renames):
        _move(*operation)
    for path, data, new in reversed(pending):
        if data is None:
            _check(path, new)
            _safe(path).unlink()
        else:
            _write(path, data, new)
    for path in reversed(dirs):
        try:
            _safe(path).rmdir()
        except OSError as exc:
            if exc.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                raise
    _save(folder, journal, status)


def apply(
    state: Path,
    game: str,
    changes: Changes,
    expected: dict[str, str],
    roots: list[Path],
    verify,
    guard=None,
) -> str:
    with _lock(state):
        files, moves = list(changes.files), list(changes.moves)
        _validate(state, roots, files, moves, [])
        before = snapshot(changes)
        if before != expected:
            raise RuntimeError("Plan snapshot no longer matches game files")
        if guard:
            guard()
        after = before.copy()
        missing_dirs = set()
        for path, data in changes.files.items():
            if path.is_dir():
                raise ValueError(f"Expected file: {path}")
            if data is None:
                # 值为 None 表示事务性删除目标文件，不创建父目录。
                after[str(path)] = MISSING
            else:
                after[str(path)] = _digest(data)
                missing_dirs.update(p for p in path.parents if not p.exists())
        dirs = sorted(missing_dirs, key=lambda p: (len(p.parts), str(p)))
        _validate(state, roots, files, moves, dirs)
        for src, dst in moves:
            if not src.is_dir() or before[str(dst)] != MISSING:
                raise ValueError(f"Cannot rename {src} -> {dst}")
            after[str(src)], after[str(dst)] = MISSING, before[str(src)]
        txn = uuid.uuid4().hex
        folder = _safe(state / "backups" / txn)
        folder.mkdir(parents=True)
        for index, path in enumerate(files):
            if before[str(path)] != MISSING:
                data = _safe(path).read_bytes()
                if _digest(data) != before[str(path)]:
                    raise RuntimeError(f"Changed during backup: {path}")
                _write(folder / f"{index}.bak", data)
        journal = {
            "id": txn,
            "game": game,
            "before": before,
            "after": after,
            "files": list(map(str, files)),
            "moves": [[str(a), str(b)] for a, b in moves],
            "created_dirs": list(map(str, dirs)),
        }
        _save(folder, journal, "prepared")
        try:
            for path in dirs:
                _safe(path).mkdir()
            for path, data in changes.files.items():
                if data is None:
                    if before[str(path)] != MISSING:
                        _check(path, before[str(path)])
                        _safe(path).unlink()
                else:
                    _write(path, data, before[str(path)])
            for src, dst in moves:
                _move(src, dst, before[str(src)])
            verify()
            if snapshot(changes) != after:
                raise RuntimeError("Files changed during verification")
            _save(folder, journal, "applied")
        except Exception:
            try:
                _undo(state, folder, journal, roots, "rolled_back")
            except Exception as exc:
                raise RuntimeError(f"Automatic rollback incomplete, recover {txn}: {exc}") from exc
            raise
        return txn


def _read(folder):
    journal = json.loads(_safe(folder / "journal.json").read_bytes())
    if not isinstance(journal, dict) or journal.get("id") != folder.name:
        raise ValueError(f"Invalid recovery journal: {folder}")
    return journal


def restore(state: Path, txn_id: str, roots: list[Path], guard=None) -> None:
    if not re.fullmatch("[a-f0-9]{32}", txn_id):
        raise ValueError("Invalid transaction id")
    with _lock(state):
        folder = state / "backups" / txn_id
        journal = _read(folder)
        if guard:
            guard(journal)
        if journal.get("status") in ("restored", "rolled_back"):
            return
        if journal.get("status") not in ("prepared", "applied"):
            raise ValueError("Invalid recovery status")
        try:
            _undo(state, folder, journal, roots, "restored")
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"Invalid journal for {txn_id}") from exc


def history(state: Path, game: str) -> list[dict]:
    base = _safe(state / "backups")
    if not base.exists():
        return []
    rows = []
    for folder in base.iterdir():
        if not re.fullmatch("[a-f0-9]{32}", folder.name):
            continue
        if not _safe(folder / "journal.json").exists():
            continue
        journal = _read(folder)
        if journal.get("game") == game:
            rows.append((folder.stat().st_mtime_ns, {k: journal[k] for k in ("id", "game", "status")}))
    return [row for _, row in sorted(rows, key=lambda item: item[0], reverse=True)]
