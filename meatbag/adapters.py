"""Adapters: one per export format, all writing the same turn (docs/distill.md, section 1).

Turn schema v2, one JSON object per turn:

  {schema, source, conv_id, title, idx, ts,
   speaker,    who wrote it, as the export names them ("self" for the export's owner;
               anyone else is hashed before it's written)
   role,       self | other | assistant
   audience,   private (you and an AI) | dm | group | public
   kind,       typed | paste | quote | forward | echo, or None until select fills it in
   text, meta}

Adapters read the platform's own export, offline, and never fetch anything. Each one
can say whether a file is its format (`sniff`) and turn it into turns (`turns`). The
first that recognises a file reads it. Every adapter ships with a synthetic fixture in
tests/fixtures/, never a real export.

v1 files (role human|assistant, summary and conv_created at the top level) still read:
`is_self` and `is_assistant` answer for both, so a turns.jsonl made before v2 works.
"""
from __future__ import annotations

import functools
import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

SCHEMA = 2
ROLES = ("self", "other", "assistant")
AUDIENCES = ("private", "dm", "group", "public")
KINDS = ("typed", "paste", "quote", "forward", "echo")


def is_self(t: Dict) -> bool:
    """The subject's own turn, in v2 (self) or v1 (human)."""
    return t.get("role") in ("self", "human")


def is_assistant(t: Dict) -> bool:
    return t.get("role") == "assistant"


def speaker_id(platform: str, handle: str) -> str:
    """Anyone but the subject is written as a hash of (platform, handle): their name stays
    in the local people graph, never in turns that travel."""
    return "h:" + hashlib.sha256(f"{platform}\0{handle}".encode()).hexdigest()[:16]


def turn(source: str, conv_id: str, title: str, idx: int, ts: Optional[str], speaker: str, role: str,
         audience: str, text: str, kind: Optional[str] = None, **meta: Any) -> Dict:
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}, not {role!r}")
    if audience not in AUDIENCES:
        raise ValueError(f"audience must be one of {AUDIENCES}, not {audience!r}")
    if kind is not None and kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS} or None, not {kind!r}")
    return {"schema": SCHEMA, "source": source, "conv_id": conv_id, "title": title, "idx": idx, "ts": ts,
            "speaker": speaker, "role": role, "audience": audience, "kind": kind, "text": text,
            "meta": {k: v for k, v in meta.items() if v not in (None, "")}}


class Adapter:
    """One export format. `name` is the turns' source; `tier` is docs/distill.md's tier."""
    name = ""
    tier = 0

    def sniff(self, path: Path) -> bool:
        raise NotImplementedError

    def turns(self, path: Path) -> Iterator[Dict]:
        raise NotImplementedError


# -- tier 1: AI chat exports (conversations.json, bare or in the export zip) ------------

def load_conversations(path: Path) -> Optional[List[Dict]]:
    """The export's conversations, parsed once per file version (sniffing and reading share it);
    None when the file isn't a conversations list at all."""
    path = Path(path).expanduser()
    try:
        st = path.stat()
    except OSError:
        return None
    return _load_cached(str(path), st.st_mtime_ns, st.st_size)


@functools.lru_cache(maxsize=2)
def _load_cached(name: str, _mtime: int, _size: int) -> Optional[List[Dict]]:
    path = Path(name)
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            name = next((n for n in z.namelist() if n.endswith("conversations.json")), None)
            if name is None:
                return None
            data = json.loads(z.read(name))
    elif path.suffix == ".json":
        data = json.loads(path.read_text())
    else:
        return None
    return data if isinstance(data, list) else None


def _first(path: Path) -> Optional[Dict]:
    try:
        convs = load_conversations(path)
    except (ValueError, OSError, zipfile.BadZipFile):
        return None
    return convs[0] if convs and isinstance(convs[0], dict) else None


def _claude_text(m: Dict) -> str:
    if m.get("text"):
        return m["text"]
    parts = [b.get("text", "") for b in m.get("content") or []
             if isinstance(b, dict) and b.get("type") == "text"]
    return "\n".join(p for p in parts if p)


class ClaudeExport(Adapter):
    """claude.ai's data export: conversations with chat_messages."""
    name, tier = "claude", 1

    def sniff(self, path):
        c = _first(path)
        if c is None:   # an export with no conversations reads as none, as it always did
            try:
                return load_conversations(path) == []
            except (ValueError, OSError, zipfile.BadZipFile):
                return False
        return "chat_messages" in c

    def turns(self, path):
        return claude_turns(load_conversations(path) or [])


def claude_turns(convs) -> Iterator[Dict]:
    for c in convs:
        idx = 0
        for m in c.get("chat_messages", []):
            text = _claude_text(m).strip()
            if not text:
                continue
            mine = m.get("sender") == "human"
            yield turn("claude", c["uuid"], c.get("name") or "", idx, m.get("created_at"),
                       "self" if mine else "claude", "self" if mine else "assistant", "private", text,
                       summary=c.get("summary"), conv_created=c.get("created_at"))
            idx += 1


def _gpt_path(c):
    """The visible branch: walk parents back from current_node."""
    mapping, node, path = c["mapping"], c.get("current_node"), []
    while node:
        path.append(mapping[node])
        node = mapping[node].get("parent")
    return reversed(path)


def _iso(t) -> Optional[str]:
    return datetime.fromtimestamp(t, timezone.utc).isoformat() if t else None


class ChatGPTExport(Adapter):
    """ChatGPT's data export: conversations as a mapping tree; only the visible branch."""
    name, tier = "gpt", 1

    def sniff(self, path):
        c = _first(path)
        return bool(c) and "mapping" in c

    def turns(self, path):
        return gpt_turns(load_conversations(path) or [])


def gpt_turns(convs) -> Iterator[Dict]:
    for c in convs:
        conv_created = _iso(c.get("create_time"))
        idx = 0
        for n in _gpt_path(c):
            m = n.get("message")
            if not m:
                continue
            role = (m.get("author") or {}).get("role")
            if role not in ("user", "assistant"):
                continue
            parts = (m.get("content") or {}).get("parts") or []
            text = "\n".join(p for p in parts if isinstance(p, str)).strip()
            if not text:
                continue
            mine = role == "user"
            yield turn("gpt", c.get("conversation_id") or c.get("id"), c.get("title") or "", idx,
                       _iso(m.get("create_time")), "self" if mine else "chatgpt",
                       "self" if mine else "assistant", "private", text, conv_created=conv_created)
            idx += 1


ADAPTERS: List[Adapter] = [ClaudeExport(), ChatGPTExport()]


def detect(path) -> Adapter:
    path = Path(path).expanduser()
    for a in ADAPTERS:
        if a.sniff(path):
            return a
    raise ValueError(f"{path}: not an export meatbag can read yet (it reads: "
                     + ", ".join(a.name for a in ADAPTERS) + ")")
