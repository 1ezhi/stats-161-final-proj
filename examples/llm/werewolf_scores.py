"""Explainable, tunable per-player role estimates derived from match memory.

The strategy prompt asks the model to weigh credibility, broken promises and
contradicted checks. Doing that arithmetic in prose is unreliable, so this
module turns the same evidence into one signed number per living seat plus the
reason trail behind it. Every contribution names its factor and weight, so a
reviewer or a match log can reconstruct why a seat looks like a wolf, and each
weight is a documented knob rather than a value buried in a sentence.

Verified facts (your own checks, your wolf roster, revealed roles) dominate the
scale; testimony only ever moves a score by a fraction of it.
"""

from collections import defaultdict
from dataclasses import dataclass, fields, replace
import os

from examples.llm.werewolf import CHECK_CLAIM, faction, seat_number, spoken_checks

ENV_PREFIX = "WEREWOLF_SCORE_"
REASON_LIMIT = 4


@dataclass(frozen=True)
class ScoreWeights:
    """Suspicion units per factor. Positive makes a seat look more like a wolf.

    Override any field with ``WEREWOLF_SCORE_<FIELD_NAME_UPPERCASE>`` in ``.env``.
    """

    verified_wolf: float = 3.0
    verified_village: float = -3.0
    accused_a_verified_wolf: float = -0.8
    attacked_a_verified_village: float = 1.2
    defended_a_verified_wolf: float = 1.0
    false_check_claim: float = 1.6
    corroborated_check: float = -0.5
    broken_vote_promise: float = 0.7
    votes_with_pack: float = 0.5
    lone_accuser: float = 0.4
    changed_position: float = 0.3
    spoke_nothing: float = 0.25
    likely_wolf: float = 1.5
    leaning_wolf: float = 0.6
    leaning_village: float = -0.3
    likely_village: float = -1.0

    @classmethod
    def from_env(cls, environ=None) -> "ScoreWeights":
        """Build from the environment. Unknown names and unparseable values are
        ignored, so a stale variable in ``.env`` can never stop a match."""
        environ = os.environ if environ is None else environ
        overrides = {}
        for field in fields(cls):
            raw = environ.get(ENV_PREFIX + field.name.upper())
            if raw is None or not raw.strip():
                continue
            try:
                overrides[field.name] = float(raw)
            except ValueError:
                continue
        return replace(cls(), **overrides)


def known_wolves(memory, facts) -> set:
    """Seats the table has effectively proven to be wolves."""
    wolves = set(memory.wolves) if memory.role == "wolf" else set()
    wolves |= {seat for seat, team in memory.checks.items() if team == "wolf"}
    for label, role in (facts.get("revealed_roles") or {}).items():
        seat = seat_number(label)
        if seat is not None and faction(role) == "wolf":
            wolves.add(seat)
    return wolves


def known_village(memory) -> set:
    """Seats your own checks cleared."""
    return {seat for seat, team in memory.checks.items() if team == "village"}


def _statements(memory, alive) -> dict:
    by_speaker = defaultdict(list)
    for message in sorted(memory.messages.values(), key=lambda row: row["id"]):
        if not message["recipients"] and message["speaker"] in alive:
            by_speaker[message["speaker"]].append(message)
    return by_speaker


def _annotations(memory, alive) -> tuple:
    """Accusations, defenses and reversals from the model's chat annotations."""
    accused, defended, changed = defaultdict(set), defaultdict(set), set()
    for source, (kind, subjects) in memory.evidence.items():
        message = memory.messages.get(source)
        if message is None or message["recipients"] or not subjects or message["speaker"] not in alive:
            continue
        if kind in ("accusation", "vote_intention"):
            accused[message["speaker"]].add(subjects[0])
        elif kind == "defense":
            defended[message["speaker"]].add(subjects[0])
        elif kind == "changed_position":
            changed.add(message["speaker"])
    return accused, defended, changed


def _ballots(memory) -> tuple:
    """Where each seat actually voted on each settled day, plus the pack's targets."""
    ballots, pack_targets = {}, defaultdict(set)
    teammates = {f"Player{seat}" for seat in memory.wolves} if memory.role == "wolf" else set()
    for day, record in memory.completed_votes.items():
        for group in record["by_target"]:
            for voter in group["voters"]:
                ballots[(day, voter)] = group["target"]
                if voter in teammates:
                    pack_targets[day].add(group["target"])
    return ballots, pack_targets


def role_scores(memory, facts, seat, weights=None) -> dict:
    """Score every living seat but your own, as ``{seat: row}``."""
    weights = ScoreWeights() if weights is None else weights
    alive = memory.alive(facts)
    if not alive:
        return {}

    statements = _statements(memory, alive)
    accused, defended, changed = _annotations(memory, alive)
    ballots, pack_targets = _ballots(memory)
    wolves, village = known_wolves(memory, facts), known_village(memory)
    day = facts.get("day")
    current_stances = memory.stances(day, alive)
    past_stances = {
        vote_day: memory.stances(vote_day, memory.voting_rosters.get(vote_day, alive))
        for vote_day in memory.completed_votes
    }
    for rows_ in (*past_stances.values(), current_stances):
        for speaker, intention in rows_.items():
            if speaker in alive:
                accused[speaker].add(intention["target"])
    support = defaultdict(int)
    for row in current_stances.values():
        support[row["target"]] += 1
    accusers = defaultdict(set)
    for speaker, targets in accused.items():
        for target in targets:
            accusers[target].add(speaker)

    rows = {}
    for player in sorted(alive - {seat}):
        label = f"Player{player}"
        reasons = []
        state = {"suspicion": 0.0}

        def add(factor, detail, message_id=None):
            delta = getattr(weights, factor)
            if not delta:  # a zeroed weight switches the factor off entirely
                return
            state["suspicion"] += delta
            reason = {"factor": factor, "delta": round(delta, 2), "detail": detail}
            if message_id is not None:
                reason["message_id"] = message_id
            reasons.append(reason)

        if player in wolves:
            add("verified_wolf", "proven wolf by your own knowledge")
        elif player in village:
            add("verified_village", "cleared by your own check")

        targeted = set(accused.get(player, ())) | {
            seat_number(ballots[(vote_day, label)]) for vote_day in memory.completed_votes
            if (vote_day, label) in ballots
        }
        pack_targets_hit = targeted & wolves
        if pack_targets_hit:
            add("accused_a_verified_wolf", f"went after the wolves {sorted(pack_targets_hit)}")
        if targeted & village:
            add("attacked_a_verified_village", f"went after the cleared {sorted(targeted & village)}")
        if defended.get(player, set()) & wolves:
            add("defended_a_verified_wolf", f"shielded the wolves {sorted(defended[player] & wolves)}")
        if player in changed:
            add("changed_position", "reversed a stated position")

        claims = [(target, team, message["id"]) for message in statements.get(player, [])
                  if CHECK_CLAIM.search(message["text"])
                  for target, team in spoken_checks(message["text"])]
        for target, team, message_id in claims:
            if target in village and team == "wolf":
                add("false_check_claim", f"said Player{target} is a wolf; your check cleared them", message_id)
            elif target in wolves and team == "village":
                add("false_check_claim", f"said Player{target} is village; your check says wolf", message_id)
            elif (team == "village" and target in village) or (team == "wolf" and target in wolves):
                add("corroborated_check", f"their Player{target} result matches a verified role", message_id)

        broken = [(vote_day, past_stances[vote_day][player]["target"], ballots[(vote_day, label)],
                   past_stances[vote_day][player]["message_id"])
                  for vote_day in sorted(memory.completed_votes)
                  if (vote_day, label) in ballots and player in past_stances[vote_day]
                  and past_stances[vote_day][player]["target"] != seat_number(ballots[(vote_day, label)])]
        if broken:
            vote_day, said, cast, message_id = broken[0]
            add("broken_vote_promise", f"Day {vote_day}: promised Player{said}, voted {cast}", message_id)

        if any(accusers.get(target) == {player} for target in accused.get(player, ())):
            add("lone_accuser", "was the only public source against someone")
        if type(day) is int and day >= 2 and not statements.get(player):
            add("spoke_nothing", "made no public statement")
        if memory.role == "wolf" and player not in memory.wolves and any(
                ballots.get((vote_day, label)) in pack_targets[vote_day] for vote_day in pack_targets):
            add("votes_with_pack", "kept landing on the wolves' chosen target")

        suspicion = state["suspicion"]
        rows[player] = {
            "seat": player,
            "suspicion": round(suspicion, 2),
            "band": _band(player, wolves, village, suspicion, weights),
            "verified": "wolf" if player in wolves else "village" if player in village else None,
            "claimed_seer": any(CHECK_CLAIM.search(message["text"]) for message in statements.get(player, [])),
            "public_statements": len(statements.get(player, [])),
            "current_support": support.get(player, 0),
            "pressure_on_pack": len(pack_targets_hit),
            "reasons": sorted(reasons, key=lambda reason: -abs(reason["delta"]))[:REASON_LIMIT],
        }
    return rows


def _band(player, wolves, village, suspicion, weights) -> str:
    if player in wolves:
        return "confirmed_wolf"
    if player in village:
        return "confirmed_village"
    if suspicion >= weights.likely_wolf:
        return "likely_wolf"
    if suspicion >= weights.leaning_wolf:
        return "leaning_wolf"
    if suspicion <= weights.likely_village:
        return "likely_village"
    if suspicion <= weights.leaning_village:
        return "leaning_village"
    return "uncertain"
