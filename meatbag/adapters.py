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

import email.utils
import functools
import hashlib
import html.parser
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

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


# -- tier 1: Claude Code session logs (~/.claude/projects/*/*.jsonl) ----------------------

# Messages Claude Code writes into the user's side that nobody typed: background-task
# notices, slash-command echoes, interruptions, other tools' relays.
_CC_WRAPPERS = ("<task-notification", "<command-", "<local-command", "<system-reminder", "<artifact-",
                "<bash-", "[Request interrupted", "[Pandemonium", "[Cross-session", "Caveat:")
_CC_PASTE = re.compile(r"<pasted_content[^>]*>.*?</pasted_content[^>]*>", re.S)
_CC_IMAGE = re.compile(r"\[Image[^\]\n]*\][ \t]*")


def _cc_files(path: Path) -> List[Path]:
    return sorted(path.rglob("*.jsonl")) if path.is_dir() else [path]


def _cc_text(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


class ClaudeCodeLogs(Adapter):
    """Claude Code's session logs: a file, or a folder of them (~/.claude/projects).

    Only what a person typed in an interactive session is theirs: tool results, hook
    output, subagent (sidechain) traffic, meta records and Claude Code's own notices are
    dropped, and so are headless runs (claude -p, the SDK), whose prompts a script wrote,
    unless include_headless. Pasted blocks and image markers come out of the text and are
    counted in meta. The assistant's text is kept as context (select needs it for echoes)."""
    name, tier = "claude-code", 1

    def __init__(self, include_headless: bool = False):
        self.include_headless = include_headless

    def sniff(self, path):
        path = Path(path)
        files = _cc_files(path) if path.is_dir() else ([path] if path.suffix == ".jsonl" else [])
        for f in files[:5]:
            try:
                with f.open(errors="ignore") as fh:
                    for line in list(fh)[:20]:
                        d = json.loads(line)
                        if isinstance(d, dict) and "sessionId" in d and d.get("type") in ("user", "assistant"):
                            return True
            except (ValueError, OSError):
                continue
        return False

    def turns(self, path):
        for f in _cc_files(Path(path)):
            yield from self._file(f)

    def _file(self, f: Path) -> Iterator[Dict]:
        idx = {}
        with f.open(errors="ignore") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(d, dict) or d.get("type") not in ("user", "assistant"):
                    continue
                if d.get("isMeta") or d.get("isSidechain"):
                    continue
                if not self.include_headless and d.get("entrypoint") not in (None, "cli"):
                    continue
                content = (d.get("message") or {}).get("content")
                if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result"
                                                     for b in content):
                    continue
                text = _cc_text(content).strip()
                if not text:
                    continue
                mine = d["type"] == "user"
                meta = {}
                if mine:
                    if text.startswith(_CC_WRAPPERS):
                        continue
                    pasted = len(_CC_PASTE.findall(text))
                    text = _CC_IMAGE.sub("", _CC_PASTE.sub("", text)).strip()
                    if pasted:
                        meta["pasted_blocks_removed"] = pasted
                    if not text:
                        continue
                sid = d.get("sessionId") or f.stem
                i = idx.get(sid, 0)
                idx[sid] = i + 1
                yield turn("claude-code", sid, Path(d.get("cwd") or "").name, i, d.get("timestamp"),
                           "self" if mine else "claude", "self" if mine else "assistant", "private", text,
                           **meta)


# -- tier 2: your own long-form writing: RSS and Atom feeds ------------------------------

class _Text(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.out: List[str] = []

    def handle_data(self, data):
        self.out.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "br", "li", "h1", "h2", "h3", "h4", "blockquote", "div"):
            self.out.append("\n")


def html_text(s: str) -> str:
    p = _Text()
    p.feed(s or "")
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", "".join(p.out))).strip()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el, *names) -> Optional[str]:
    for c in el:
        if _local(c.tag) in names and (c.text or "").strip():
            return c.text
    return None


def _date(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    s = s.strip()
    try:
        return email.utils.parsedate_to_datetime(s).isoformat()
    except (TypeError, ValueError):
        return s   # Atom dates are ISO already


class Feed(Adapter):
    """An RSS or Atom feed of your own posts (a blog, a newsletter's feed), saved as a file.
    Each post is one turn: yours, public, its HTML read as text."""
    name, tier = "feed", 2

    def sniff(self, path):
        path = Path(path)
        if not path.is_file() or path.suffix.lower() not in (".xml", ".rss", ".atom"):
            return False
        head = path.read_text(errors="ignore")[:2000]
        return "<rss" in head or "<feed" in head

    def turns(self, path):
        import xml.etree.ElementTree as ET
        root = ET.parse(str(path)).getroot()
        items = [e for e in root.iter() if _local(e.tag) in ("item", "entry")]
        feed_title = _child(root.find("{*}channel") if root.find("{*}channel") is not None else root, "title") or ""
        for i, e in enumerate(items):
            body = _child(e, "encoded", "content") or _child(e, "description", "summary") or ""
            text = html_text(body)
            if not text:
                continue
            link = _child(e, "link", "guid", "id")
            if link is None:
                ln = next((c for c in e if _local(c.tag) == "link"), None)
                link = ln.get("href") if ln is not None else None
            yield turn("feed", link or f"{Path(path).stem}-{i}", _child(e, "title") or "", 0,
                       _date(_child(e, "pubDate", "published", "updated", "date")), "self", "self", "public",
                       text, feed=feed_title, author=_child(e, "creator", "author"))


# -- tier 2: your own long-form writing: a folder of Markdown ----------------------------

_MD_SUFFIXES = (".md", ".markdown")
_MD_SKIP = {"node_modules", "templates", "_templates"}
_FRONT = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*\n", re.S)
_FILE_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def _md_files(path: Path) -> List[Path]:
    """Notes under path, leaving out hidden folders (.obsidian, .git, .trash) and templates."""
    out = []
    for f in sorted(path.rglob("*")):
        rel = f.relative_to(path).parts
        if f.suffix.lower() not in _MD_SUFFIXES or not f.is_file():
            continue
        if any(p.startswith(".") or p.lower() in _MD_SKIP for p in rel[:-1]) or rel[-1].startswith("."):
            continue
        out.append(f)
    return out


def _front(text: str) -> Tuple[Dict[str, str], str]:
    """YAML front matter's flat keys (title, date, draft...) and the text after it."""
    m = _FRONT.match(text)
    if not m:
        return {}, text
    keys = {}
    for line in m.group(1).splitlines():
        k, sep, v = line.partition(":")
        if sep and k.strip() and not k.startswith((" ", "\t", "-")):
            keys[k.strip().lower()] = v.strip().strip("'\"")
    return keys, text[m.end():]


def md_text(s: str) -> str:
    """Markdown as plain text: links and wikilinks keep their words, images and comments go.
    Quoted (>) and fenced lines stay: select takes them out of what's typed."""
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"!\[\[[^\]]*\]\]|!\[[^\]]*\]\([^)]*\)", "", s)
    s = re.sub(r"\[\[([^\]|]*)\|([^\]]*)\]\]", r"\2", s)
    s = re.sub(r"\[\[([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


class MarkdownFolder(Adapter):
    """A folder of your own Markdown: a notes vault, a blog kept in git. Each note is one
    turn, yours. Private unless its front matter says it was published (published: true,
    or draft: false), because a vault is mostly for you. The date comes from front matter,
    else a YYYY-MM-DD in the file name, else none: a file's mtime is when it was copied,
    not written, so it isn't used. meta.date_from says which. Notes can hold other people's
    words (pasted mail, meeting notes): select and redact handle those as for any export."""
    name, tier = "markdown", 2

    def sniff(self, path):
        path = Path(path)
        return path.is_dir() and bool(_md_files(path))

    def turns(self, path):
        path = Path(path)
        for f in _md_files(path):
            keys, body = _front(f.read_text(errors="ignore"))
            text = md_text(body)
            if not text:
                continue
            ts, date_from = keys.get("date") or None, "front matter"
            if not ts:
                m = _FILE_DATE.search(f.name)
                ts, date_from = (m.group(1), "file name") if m else (None, None)
            h1 = re.match(r"#\s+(.+)", body.lstrip())
            title = keys.get("title") or (h1.group(1).strip() if h1 else f.stem)
            published = keys.get("published", "").lower() == "true" or keys.get("draft", "").lower() == "false"
            yield turn("markdown", str(f.relative_to(path)), title, 0, ts, "self", "self",
                       "public" if published else "private", text, date_from=date_from)


ADAPTERS: List[Adapter] = [ClaudeExport(), ChatGPTExport(), ClaudeCodeLogs(), Feed(), MarkdownFolder()]


def detect(path) -> Adapter:
    path = Path(path).expanduser()
    for a in ADAPTERS:
        if a.sniff(path):
            return a
    raise ValueError(f"{path}: not an export meatbag can read yet (it reads: "
                     + ", ".join(a.name for a in ADAPTERS) + ")")
