# Ledgers

`predictions.jsonl`: bets, recorded before they're checked.
`wf.jsonl`: {agent}'s mistakes, counted, each with the change that stops
the next one. Spec: `docs/ledger.md` in gremlincore. Target: zero.
`said.jsonl`: your corrections, word for word, and the rule each one sets.
`landed.jsonl`: moves of {agent}'s that you said were it, in your words.
`meatbag distill --into-ledger` seeds both with candidates; the rules are yours to write.
