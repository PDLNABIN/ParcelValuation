from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

MAX_CHUNK_CHARS = 2200  # jina-v3 caps at 8192 tokens; this keeps chunks well under that


def repair_text(text: str) -> str:
    if "à¤" not in text and "à¥" not in text:
        return text
    try:
        return text.encode("cp1252").decode("utf-8")
    except UnicodeError:
        return text


def split_on_serials(text: str, max_chars: int) -> list[str]:
    lines = text.splitlines()
    chunks: list[str] = []
    current: list[str] = []

    def is_new_serial(line: str) -> bool:
        first_cell = line.strip().strip("|").split("|")[0].strip()
        return bool(re.match(r"^[0-9०-९]+", first_cell))

    for line in lines:
        current_len = sum(len(l) for l in current)
        if current and is_new_serial(line) and current_len >= max_chars:
            chunks.append("\n".join(current))
            current = [line]
        else:
            current.append(line)
    if current:
        chunks.append("\n".join(current))
    return chunks


def chunk_markdown(path: Path) -> list[dict[str, Any]]:
    text = repair_text(path.read_text(encoding="utf-8", errors="replace"))
    lines = text.splitlines()

    chunks: list[dict[str, Any]] = []
    heading_stack: list[str] = []
    buffer: list[str] = []

    def flush():
        if not buffer:
            return
        breadcrumb = " > ".join(heading_stack)
        body = "\n".join(buffer).strip()
        if not body:
            return
        for piece in split_on_serials(body, MAX_CHUNK_CHARS):
            piece = piece.strip()
            if piece:
                chunks.append({"heading": breadcrumb, "text": piece})
        buffer.clear()

    for raw_line in lines:
        line = raw_line.rstrip()
        if line.strip().startswith("#"):
            flush()
            heading = line.lstrip("#").strip().strip("*").strip()
            level = len(line) - len(line.lstrip("#"))
            heading_stack = heading_stack[: max(level - 1, 0)]
            heading_stack.append(heading)
            continue
        buffer.append(line)
    flush()

    for i, c in enumerate(chunks):
        c["source_file"] = str(path)
        c["chunk_index"] = i
        c["chunk_id"] = hashlib.sha1(f"{path}|{i}".encode("utf-8")).hexdigest()[:12]
        c["full_text"] = f"[{Path(path).stem}] {c['heading']}\n{c['text']}"
    return chunks


def chunk_all(docs_dir: str | Path, pattern: str = "*.md") -> list[dict[str, Any]]:
    all_chunks: list[dict[str, Any]] = []
    for path in sorted(Path(docs_dir).glob(pattern)):
        all_chunks.extend(chunk_markdown(path))
    return all_chunks
