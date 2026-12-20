"""Shared `.git/info/exclude` marked-block editor (stdlib-only, Python 3.8+)."""

from __future__ import annotations

from pathlib import Path


class ExcludeBlockError(Exception):
    """Raised when a managed `.git/info/exclude` marker block is corrupted."""


def split_exclude(data: bytes, begin_marker: str, end_marker: str):
    """Return `(lines_without_block, first_index_or_None, block_count)`."""
    begin, end = begin_marker.encode("utf-8"), end_marker.encode("utf-8")
    kept, first, inside, blocks = [], None, False, []
    for line in data.splitlines(keepends=True):
        bare = line.rstrip(b"\r\n")
        if bare == begin:
            if inside:
                raise ExcludeBlockError("exclude 표시 블록이 깨졌다(begin 중복)")
            inside = True
            blocks.append([line])
            if first is None:
                first = len(kept)
        elif bare == end:
            if not inside:
                raise ExcludeBlockError("exclude 표시 블록이 깨졌다(begin 없는 end)")
            inside = False
            blocks[-1].append(line)
        elif inside:
            blocks[-1].append(line)
        else:
            kept.append(line)
    if inside:
        raise ExcludeBlockError("exclude 표시 블록이 깨졌다(end 없음)")
    return kept, first, len(blocks)


def with_block(data: bytes, begin_marker: str, end_marker: str, block_bytes: bytes) -> bytes:
    kept, first, _ = split_exclude(data, begin_marker, end_marker)
    if first is not None:
        return b"".join(kept[:first]) + block_bytes + b"".join(kept[first:])
    body = b"".join(kept)
    if body and not body.endswith(b"\n"):
        body += b"\n"
    return body + block_bytes


def without_block(data: bytes, begin_marker: str, end_marker: str) -> bytes:
    kept, _, _ = split_exclude(data, begin_marker, end_marker)
    return b"".join(kept)


def is_link(path: Path) -> bool:
    """True when `path` is a symlink or Windows junction."""
    if path.is_symlink():
        return True
    if hasattr(path, "is_junction"):
        try:
            return bool(path.is_junction())
        except OSError:
            return False
    return False
