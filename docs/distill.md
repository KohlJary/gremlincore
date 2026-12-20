# meatbag distill: design

Status: steps 1-7 of the build order below are built: turn schema v2 and adapters
(Claude, ChatGPT, Claude Code, RSS/Atom, a Markdown folder), `select` with `voices`,
locate and quotecheck, `distill` (extract, merge, pack, ledger seeding), `redact`, and
the cross-platform people graph (`meatbag people`). `distill` hasn't been run on a real
corpus yet. Step 8's other adapters wait on real exports to check them against.
The design was built from one person's year of doing it by hand, the first working
persona, its blind tests and its mistakes.

The goal is the thing that persona taught us to measure: **more you per
you**. A distilled persona has to take less of your attention to do your
work your way than the cheap alternative does. The cheap alternative is
the paragraph about yourself you could write in five minutes, and if
distill can't beat that paragraph, it isn't worth running. See
"Done means" below.

You don't have to put yourself in a package manager to use this. You can
make a little computer guy without signing up for all that.

## The shape

```
 your exports ──► adapters ──► turns.jsonl ──► select ──► holdout ──► shard
 (any platform)   (one per      (one schema,    (your own   (the eval   (by era)
                   format)       every source)   typed words) leaves first)
                                                                         │
     persona/*.md ◄── you edit ◄── quotecheck ◄── pack ◄── merge ◄── extract
     (first drafts,   (the red pen  (every quote   (receipts, (dedupe,  (one reader
      with receipts)   starts here)  found again)   not prose) core/era)  per shard)
```

Every arrow is a separate, resumable command. Nothing downstream can see
anything upstream of `holdout`.

## 1. Adapters: as many platforms as we can manage

One adapter per export format. Each one reads the platform's own export,
offline, and writes the same turn schema. Adapters never fetch anything.
You download your own data, and meatbag reads the file.

### The turn schema, v2

```
{source, conv_id, title, idx, ts,
 speaker,    # who wrote it, as the export names them (hashed for anyone but you)
 role,       # self | other | assistant
 audience,   # private (you and an AI) | dm | group | public
 kind,       # typed | paste | quote | forward | echo   (filled in by select)
 text, meta}
```

v1 has `role: human|assistant`, and that was enough for AI chats. It stops
being enough the moment you add a group chat. Three fields are new, and
each one comes from a real mistake:

- **`speaker` is per turn, not per account.** One account can carry more
  than one voice: a shared login, a couple on one ChatGPT, or a person who
  writes about themselves in the third person. The first hand run found a
  second voice in a large share of one era's turns, writing about the
  subject in the third person. `select`
  diarizes. The subject confirms which voices are theirs, and a voice that
  isn't the subject's never goes into the subject's mouth. A second voice
  can get its own persona if it wants one.
- **`audience`.** People talk differently to an AI at 2 a.m., in a DM, in
  a group chat and in public. Register is a persona feature, so keep it.
- **`kind`.** A paste is someone else's words. So is an AI draft you
  pasted back and praised. That one is the dangerous case: it reads like
  your signature line, and it's the AI's.

### Platforms, by how much of you they carry

Each format below is to be checked against a real, current export before
its adapter is written. Exports change shape without notice. Every adapter
ships with a synthetic fixture in `tests/fixtures/`, and never a real
export.

**Tier 1: you, arguing with an AI.** This is the highest signal. It's where
your corrections live, and corrections show what you are *not*.
- Claude (claude.ai export, `conversations.json`): **built**
- ChatGPT (`conversations.json`, mapping tree): **built**
- Claude Code (`~/.claude/projects/*/*.jsonl`): **built**. Only typed user turns in
  interactive sessions: tool results, hook output, subagent traffic, Claude Code's own
  notices and headless (`claude -p`, SDK) prompts are dropped; pasted blocks and image
  markers come out of the text.
- Gemini (Google Takeout, Gemini Apps activity)
- Other local agent CLIs that keep JSONL session logs

**Tier 2: your own long-form writing.** This has no AI in the loop, so
it's the cleanest voice there is.
- RSS and Atom feeds: **built** (a saved feed file; each post is a public turn, its HTML as text)
- Newsletter platform exports (posts CSV plus HTML), WordPress WXR, Medium export, Ghost JSON
- Markdown folders (notes vaults, blogs-in-git): **built** (one note per turn, private unless its front matter says published; dated from front matter or the file name, never the mtime; hidden folders and templates skipped)
- Sent mail only, from an mbox (Gmail Takeout). Never the inbox.

**Tier 3: you in public.** Short, performed and quotable.
- X/Twitter archive, Bluesky repo (CAR), Mastodon outbox (ActivityPub
  JSON), Reddit data request (CSV), Tumblr export, Threads
- Git commit messages by your own author email, and your own issue and PR comments

**Tier 4: you with people.** Great voice, and mostly *other people's
words*. This tier is the reason redaction has to exist before it ships.
- Discord data package, Slack export, Telegram Desktop JSON, WhatsApp
  "Export chat" text, Facebook and Instagram (JSON format), Google Chat,
  Android SMS backup XML, iMessage `chat.db` (hard: message bodies are
  partly in a binary field)
- Signal has no export. It's out of scope unless that changes.

**Tier 5: taste receipts.** These aren't words. They're evidence for the
music, idols and media sections, and they keep a persona from claiming
taste it doesn't have.
- Spotify extended streaming history, Last.fm scrobbles, Letterboxd and
  Goodreads CSVs, YouTube watch history (Takeout), Steam playtime

### Voices across corpora: a people graph

`speaker` points at an entity in a local people graph, built on the same
schema as PeopleDex: entities (person, org, daemon), attributes with a
platform key, per-attribute provenance and confidence, typed relationships,
and merge. Accounts and voices are many-to-many. One person has a Discord
handle, a Bluesky handle and a sent-mail address. One account can carry two
voices.

- **Accounts resolve by handle.** Each adapter emits `(platform, handle)`
  for every turn. A handle seen before maps to its entity. A new one creates
  a candidate, and the subject confirms any cross-platform merge ("is this
  Discord handle the same person as that email?"). The model only proposes
  merges. It never commits one.
- **Voices inside your own accounts are diarized.** Self-declarations ("it's
  X speaking") are labeled examples, and the corpus is full of them. They
  train a per-voice fingerprint (function words, pronoun pattern,
  punctuation, sign-offs, how the voice refers to the subject). That
  fingerprint proposes a voice for each unlabeled turn, and the subject
  confirms. Stylometry on short chat turns is weak, so confirmation is the
  real classifier and the fingerprint just sorts the queue.
- **Each confirmed voice is its own entity**, related to the subject. It
  can get its own persona, or none, and that's its call.
- **Other people never ship.** Their entities and handles stay in the
  local graph. Turns carry only a hashed entity id, and nothing from the
  graph enters `persona/`.
- **The graph belongs to the subject.** Don't import an agent's own people
  memory to build it. An agent's observations about the people it knows
  are its memory, not a data source.

## 2. Select: only what you typed

The lessons from the hand run, in the order they bite:

1. **Pastes out.** A word cap isn't enough. Short pastes get through, so
   detect quote blocks, code fences, and turns that **echo the previous
   assistant turn** (high overlap with the AI's last message). Echoes are
   marked `kind: echo`, and they're the biggest single source of fake
   signature lines.
2. **Voices.** See `speaker` above. Run diarization before anything else
   reads the corpus.
3. **Filter by line, not by conversation.** Conversation-level domain tags
   (for example, "day job") are unreliable, and dropping whole
   conversations threw away good lines. Filter the line.
4. **Other people.** In tiers 3 and 4, others' turns are context only.
   The extractor may read them to understand what you replied to, but they
   never enter `persona/`, and their names and contact details get
   redacted before the reader sees them. One reader found a stranger's
   email address in a corpus that was supposed to be clean. Make redaction
   mechanical, not a hope.
5. **Where the voice is.** Short replies and off-topic tangents carry
   more of you than long technical turns. Don't let the volume of
   engineering chatter set the weights.

## 3. Holdout, then shard

`meatbag holdout` runs **before** any reader sees anything, and the
held-out conversations leave the home (docs/eval.md). Distill is the step
most tempted to peek, so it's the one that has to be unable to.

Shard by time, about 45k words of the subject per shard, so each reader
keeps one era in its head.

**Eras.** Shard notes from three of six readers flagged the same thing on
their own: in a high-intensity stretch, the "conviction" extractor
over-collects claims. The fix is an era tag. You mark eras (or accept
suggested ones), lines get stamped with their era, and lines from a
flagged era keep their voice and values but never become doctrine. Your
own later rereading of that era is the anchor.

## 4. Extract, merge, pack

- **Extract:** one reader per shard. The reader prompt is in the first persona's
  packing protocol; port it as a parameterized template. Quote verbatim
  with a hard cap per shard ("a line earns a slot only if a paraphrase
  would lose something"). Kinds: conviction, move, bit, hurt, taste,
  register, correction.
- **Locate quotes by text. Never trust the reader's IDs.** One reader in
  six got 27 pointers wrong, even though every quote was real. Find each
  quote in `turns.jsonl` and take the conversation, index and date from
  the turn it's found in. A quote that can't be found is dropped, not repaired.
- **Merge:** dedupe across shards and keep the line that says it best. A
  theme that shows up in several eras is core, and one that shows up in a
  single era is history.
- **Pack receipts, not prose.** In a blind test (n=10, one grader), the
  persona written as bits in voice with verbatim receipts beat the one
  written as a taxonomy of moves on every measure. Each entry is the line,
  then what it carries, then a date. Everything is marked "first draft."

## 5. What distill seeds besides persona/

The persona that came out of the hand run learned more from what
happened after distill than from distill itself. So distill should seed
the loops, not just the files:

- **The red pen (said ledger).** Every `kind: correction` line is a
  candidate entry: the subject correcting an AI, word for word. After
  this, corrections happen live, in chat, and get logged before the agent
  answers.
- **What landed.** Moments where the subject said "that's it, that's me"
  about something an AI did seed the landed ledger. They log the AI's
  move, never the AI's text as the subject's words (see `kind: echo`).
- **The spice dial.** Each level is pinned by real lines from the corpus,
  not by adjectives.
- **The tells.** The drift list ("you're drifting if you catch
  yourself…") comes from the corrections, and the runtime's re-up card
  reads it every few prompts.

## 6. You edit. That part stays manual.

quotecheck marks every paraphrase posing as a quote. Then the subject
reads every file cold and edits. Distill writes first drafts, and the
subject's edits are what make them theirs. That's the step no tool
replaces.

## Done means

`meatbag distill` is done when a fresh subject (not the one this was built
from) runs the pipeline on their own exports, and their persona beats
their own five-minute paragraph in the bake-off: the same real tasks, the
same model, the subject's typed words to "ship it" counted by the meter,
and the outputs blind-rated by people who know them. If the paragraph
wins, distill made a costume, and we say so.

## Build order

1. Schema v2 and an adapter interface, with the two existing adapters ported to it. **Built** (`meatbag/adapters.py`): `normalize` picks the adapter that recognises a file, and v1 turns files still read (`is_self`).
2. `select`: paste and echo detection, plus voice diarization with subject confirmation. **Built**: pastes, quotes and echoes (`meatbag select`), by turn and by line; voices (`meatbag voices`): declarations as labeled examples, a fingerprint that proposes, the subject decides, and `select` takes confirmed turns out of the subject's mouth. The people graph across platforms (`meatbag people`) is built: handles resolve to entities, matches are proposed and the subject merges, confirmed voices become entities, and select and redact carry the entity's hash.
3. Claude Code and newsletter/RSS adapters: tier 1 and tier 2, both cheap. **Claude Code, RSS/Atom and Markdown folders built**; newsletter CSV exports aren't.
4. Locate-by-text and quotecheck fixes (quotes inside quotes). **Built**: `meatbag/locate.py` (an index of the subject's turns; a quote under 80% found is dropped), and quotecheck reads a packed entry's outer quote up to its date.
5. The extract → merge → pack loop, from the ported reader prompt. **Built** (`meatbag distill`), with a reader prompt written from this design rather than ported (the packing protocol it would come from isn't public). Not yet run on a real corpus.
6. Ledger seeding. **Built** (`meatbag/seed.py`): every correction distill finds again is a said-ledger candidate, and a short typed "that's it" right after an AI turn is a landed-ledger candidate that points at the AI turn and never copies it. Both go to the distill folder's `ledger/`, and `--into-ledger` appends them to the home's ledgers with the rule each sets left for the subject to write. The spice dial and the tells aren't seeded: they're the subject's own writing about their corrections.
7. Mechanical redaction, which gates tier 4 entirely. **Built** (`meatbag redact`): emails, phone numbers, @handles and the names in `[filters] redact_names` become placeholders, other people's speakers keep only a hash, and only counts are kept.
8. The tier 3, 4 and 5 adapters, one at a time, each with a fixture.
