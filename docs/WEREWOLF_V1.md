# Werewolf V1

## Starting point

The instructor's starter is Git commit `d94be8c` at the locally recorded
`upstream/main`. The runtime and the generic and Werewolf LLM examples are
already part of that base. The local working tree contains earlier project
changes to the Werewolf prompt, vote parsing, timing, provider configuration,
documentation and tests. V1 adds a separate factory and leaves those edits
available for comparison. It reuses the provider, legal choices, vote history
normalization and verified public ballot rendering.

## How a match works

1. The CLI loads the selected factory. The worker creates one agent instance
   per seat and match. See `agent/__main__.py` and `altruagent/worker.py`.
2. The runner in `altruagent/runner.py` calls `choose_message` when discussion
   is open and `choose_action` when the server requests a legal move.
   `game_state.phase` identifies the move as a seer check, wolf night target
   or day vote. This remains separate from the platform phase.
3. `MatchMemory.observe` in `examples/llm/werewolf_memory.py` merges server
   facts and chat receipts. It indexes messages by server sequence number,
   keeps the agent's previous speech and verified seer results, and connects
   selected chat evidence and tentative role guesses to their original quotes.
   Vote intentions summarize explicit public statements. The server reveals
   the actual ballots after the vote.
4. `WerewolfV1.decide` makes one primary structured call in normal play.
   `examples/werewolf_v1_strategy.md` supplies role-specific priorities,
   including when to sacrifice a wolf teammate. Conditional endgame outcomes
   are calculated from feasible living wolf counts. Candidate actions use the
   current legal IDs, so larger tables retain Player7 as a valid target.
   `role_scores` in `examples/llm/werewolf_scores.py` turns the inference the
   prompt used to ask for in prose into one signed number per living seat plus
   the named reasons behind it: verified checks and revealed roles dominate,
   while testimony-sized factors (a contradicted check claim, a promise the
   ballot broke, a lone accuser, silence, voting with the pack) move it by a
   fraction. Every factor is a field on `ScoreWeights`, overridable at launch
   with `WEREWOLF_SCORE_<FACTOR>`; a zero switches that factor off. The same
   rows drive `fallback`, which now ranks per phase (the vote removes the
   likeliest wolf, the kill the seat pressuring the pack hardest, a check the
   most informative target) instead of a hand-tuned tuple.
5. One optional reviewer independently proposes a decision using the same
   state. It runs on selected endgame votes, visible pressure on a verified
   teammate, consequential seer disclosure, and since the night-phase change
   also on a contested night kill (two rival seer claims, two targets equally
   damaging, or a kill that itself reaches parity) and on a night check that
   could settle a rival claim. The selector retains the primary action unless
   the reviewer returns a different valid decision with a relevant issue and
   supporting evidence. Night issues are grounded in the supplied tables rather
   than a public quote, since a hidden action has none. The reviewer shares the
   provider, has a smaller time budget, and can run once per day per decision
   and engine phase — the phase is part of the key, so a night review no longer
   consumes the same day's vote review. Late or invalid responses leave the
   primary action in place.
6. The runner sends the game action or in-game message. The action rationale
   stays local. If the primary action fails, a legal fallback uses known checks,
   uninvestigated targets and explicit support where available.

The original prompt and entry point remain usable. Both versions use the
existing provider configuration.

## Research

Wang's paper studies the timing of the seer's disclosure. Its equilibrium
analysis assumes truthful announcements, which differs from the tournament.
V1 compares the likely benefit of disclosure against the risk of losing the
seer and uses the actual platform's victory rules for endgame calculations.
[Wang, Optimal Strategy in the Werewolf Game](https://arxiv.org/abs/2408.17177)

## Running and verification

Run from the repository directory with the project's Python environment.

```sh
python -m agent --check-tournament --agent examples.werewolf_v1
python -m agent --match --agent examples.werewolf_v1
WEREWOLF_V1_REVIEW=0 python -m agent --match --agent examples.werewolf_v1
WEREWOLF_SCORE_LONE_ACCUSER=0.8 python -m agent --match --agent examples.werewolf_v1
python -m pytest -q
```

The focused tests exercise the reviewer with the same scenario on and off,
a potential teammate sacrifice, a seer reveal, deadlines, the legal fallback
path, and a scripted match through the starter's runner. `tests/test_werewolf_v1.py`
adds the contested night kill, the rival-seer night check, an uncontested night
that must not spend a review, one day where the night review and the vote
review both run, and a full scripted match whose provider answers whatever
schema the agent sends — so a schema the agent can no longer fill fails the run
instead of only showing up against a live model. `tests/test_werewolf_scores.py`
covers each score factor, which
seat a claim binds to, and the weight overrides.

Verified on 2026-12-03 with the `stats-261` environment: the full suite passed
857 tests, `--check-tournament` reported every line green including building this
factory, and one live DeepSeek night-kill decision ran through the primary and
the reviewer with the model citing `role_scores` in its rationale. Competitive
performance and reviewer latency across real games remain unmeasured. The live
check should also confirm which seer observation formats the server emits,
since structured disclosure uses recognized check formats.
