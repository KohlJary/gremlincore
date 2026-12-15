# Export formats

`meatbag normalize` reads the export zip, or the `conversations.json`
inside it, and writes one turn per line to `data/turns.jsonl`:

```
{schema, source, conv_id, title, idx, ts, speaker, role, audience, kind, text, meta}
```

That's turn schema v2 (docs/distill.md, section 1). `role` is `self`, `other` or
`assistant`; `speaker` is `self` for you and the assistant's name for the AI (anyone
else is a hash); `audience` is `private` for an AI chat; `kind` stays empty until
`select` fills it in. A Claude conversation's `summary` and both exports'
`conv_created` are in `meta`. `idx` counts kept turns within a conversation (empty
turns are skipped). Each format has an adapter (`meatbag/adapters.py`), and the first
that recognises the file reads it: a conversation with `chat_messages` is Claude's,
one with a `mapping` is ChatGPT's. Files written before v2 (`role` human or
assistant, `summary` at the top) still read. Synthetic examples of both live in
`tests/fixtures/`.

## Claude (claude.ai: Settings, Privacy, Export data)

A list of conversations:

```json
[{"uuid": "c-0001", "name": "Barbecue logistics", "summary": "...",
  "created_at": "2025-05-02T14:00:00Z",
  "chat_messages": [
    {"sender": "human", "text": "Help me plan a barbecue for twelve.", "created_at": "..."},
    {"sender": "assistant", "text": "", "content": [{"type": "text", "text": "..."}], "created_at": "..."}]}]
```

`text` is used when present, else the `text` blocks in `content` are joined.

## ChatGPT (Settings, Data controls, Export)

A list of conversations, each a tree of nodes:

```json
[{"title": "HOA bounce castle", "conversation_id": "g-0001", "create_time": 1735000000.0,
  "current_node": "a2",
  "mapping": {"a2": {"parent": "u2", "message": {"author": {"role": "assistant"},
              "content": {"parts": ["..."]}, "create_time": 1735000040}}, "...": {}}}]
```

Only the visible branch is read: from `current_node` back through
`parent` to the root, so regenerated answers you abandoned don't count.
System and tool messages are dropped; string `parts` are joined.

## Other sources

Anything else you wrote yourself (issues, posts, Claude Code prompts)
comes in through `meatbag voice`, which reads nothing until you list
sources in `gremlin.toml` `[voice]`.

Other people are in your transcripts. Nothing here redacts them yet; see
the README.

## Claude Code session logs (`~/.claude/projects`)

Point `meatbag normalize` at the folder, or at one session's `.jsonl`. Each session is
a conversation (`conv_id` is its session id, `title` the project folder's name). Only
what you typed in an interactive session counts as yours: tool results, hook output,
subagent (sidechain) traffic, meta records, Claude Code's own notices (task
notifications, command echoes, interruptions) and headless runs (`claude -p`, the
SDK, whose prompts a script wrote) are dropped. Pasted blocks and image markers come out
of the text and are counted in `meta.pasted_blocks_removed`. The assistant's text is
kept as context, so `select` can spot an AI draft pasted back.

## RSS and Atom feeds

A saved feed file (`.xml`, `.rss` or `.atom`) of your own posts. Each post is one turn:
`role` self, `audience` public, its HTML read as text, `meta.feed` the feed's title.
Empty posts are skipped. Feeds usually carry only recent posts; a platform's full
export (not read yet) has the rest.
