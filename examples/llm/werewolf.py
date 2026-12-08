"""Normalize server-provided Werewolf facts for the model."""

from collections import Counter, defaultdict
from dataclasses import replace
import re

from altruagent import SendMessage
from examples.llm.base import Choice, InvalidChoice, object_schema


_PAST_BALLOT_CLAIM = re.compile(
    r"\bvoted\b|\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen)\s+votes?\b|\b(?:votes|ballots)\s+(?:went|landed|were cast)\b",
    re.IGNORECASE,
)

# Seer-claim wording shared by the outgoing-message validator and the role scorer.
SEER_IDENTITY = r"I(?:\s+am|['’]m)\s+(?:(?:the|a)\s+)?seer"
CHECK_CLAIM = re.compile(rf"\b(?:{SEER_IDENTITY}|I\s+(?:have\s+)?(?:checked|investigated))\b", re.I)
PLAIN_CHECK = re.compile(
    rf"^\s*(?:{SEER_IDENTITY}(?:[.!:]\s*|,?\s+and\s+))?"
    r"I\s+(?:have\s+)?(?:checked|investigated)\s+Player(\d+)(?:\s+last night)?"
    r"(?:\s*[:=]\s*|[,;.]?\s+(?:and\s+)?(?:found(?:\s+that)?\s+)?"
    r"(?:they|Player\1)(?:\s+(?:are|is|were)|['’]re)\s+)"
    r"(?:a\s+)?(werewolf|wolf|villager|non-wolf)\b\s*(?:[.!]|$)",
    re.I,
)
# Another seat's claim, anywhere inside their message: "Player4 is a werewolf",
# "I checked Player4: werewolf". The lookahead keeps "Player9 is the seer" (an
# accusation about someone else's role) from reading as a check result, and the
# gap cannot cross a second seat's name, so "Player4 is not the seer, Player5 is
# a wolf" attaches the result to Player5 rather than to Player4.
SPOKEN_CHECK = re.compile(
    r"\bPlayer(\d+)\b(?!\s+(?:am|are|is|['’]re)\s+(?:the\s+)?seer)"
    r"(?:(?!Player\d)[^.!?]){0,40}?"
    r"(?:\b(?:are|is|were|['’]re)\s+(?:a\s+|the\s+)?|[:=\-]\s*)"
    r"(werewolf|wolves|wolf|villager|non-wolf)\b",
    re.I,
)


def faction(role: str) -> str:
    return "wolf" if role.casefold() in {"wolf", "werewolf"} else "village"


def spoken_checks(text: str) -> list[tuple[int, str]]:
    """Every "PlayerN is a wolf/villager" claim inside one message, as seat pairs."""
    return [(int(target), faction(role)) for target, role in SPOKEN_CHECK.findall(text)]


def seat_number(label: str) -> int | None:
    match = re.fullmatch(r"[Pp]layer(\d+)", str(label).strip()) if isinstance(label, str) else None
    return int(match[1]) if match else None


def table_facts(raw: dict) -> dict:
    game = raw.get("game_state") or {}
    if not isinstance(game, dict):
        return {}

    roster = [player for player in raw.get("players") or [] if isinstance(player, dict)]
    names = Counter(player.get("name") for player in roster if isinstance(player.get("name"), str))
    by_name = {
        player["name"]: f'Player{player["position"]}'
        for player in roster
        if type(player.get("position")) is int and isinstance(player.get("name"), str)
        and names[player["name"]] == 1
    }
    seats = {f'Player{player["position"]}' for player in roster if type(player.get("position")) is int}

    def seat(value):
        if isinstance(value, dict):
            value = value.get("position", value.get("name"))
        if type(value) is int:
            value = f"Player{value}"
        if not isinstance(value, str):
            return None
        if value in seats:
            return value
        return by_name.get(value)

    history = game.get("vote_history")
    rows = history if isinstance(history, list) else []
    if isinstance(history, dict):
        rows = [{"day": day, "votes": votes.get("votes", votes) if isinstance(votes, dict) else votes}
                for day, votes in history.items()]
    completed_votes = []
    for record in rows:
        if not isinstance(record, dict):
            continue
        day, votes = record.get("day"), record.get("votes")
        if not (type(day) is int or isinstance(day, str) and day.isdecimal()):
            continue
        ballots = votes
        if isinstance(votes, list):
            if any(not isinstance(vote, dict) or not ({"target", "voted_for", "vote"} & vote.keys()) for vote in votes):
                continue
            ballots = [(vote.get("voter", vote.get("player")),
                        vote.get("target", vote.get("voted_for", vote.get("vote")))) for vote in votes]
        elif isinstance(votes, dict):
            ballots = list(votes.items())
        if not isinstance(ballots, list) or not ballots:
            continue

        voters_by_target = defaultdict(list)
        seen_voters = set()
        for voter, target in ballots:
            voter_id = seat(voter)
            target_id = seat(target)
            if target is None:
                target_id = "No target recorded"
            elif isinstance(target, str) and target.strip().casefold() == "abstain":
                target_id = "Abstain"
            if voter_id is None or voter_id in seen_voters or target_id is None or voter_id == target_id:
                break
            seen_voters.add(voter_id)
            voters_by_target[target_id].append(voter_id)
        else:
            completed_votes.append({
                "day": int(day),
                "by_target": [
                    {"target": target, "count": len(voters), "voters": sorted(voters, key=_seat_number)}
                    for target, voters in sorted(
                        voters_by_target.items(), key=lambda item: (-len(item[1]), _seat_number(item[0]))
                    )
                ],
            })

    alive = game.get("alive")
    alive_seats = [seat(player) for player in alive] if isinstance(alive, list) else []
    dead = game.get("dead")
    revealed_roles = {}
    if isinstance(dead, list):
        for player in dead:
            if isinstance(player, dict) and (player_id := seat(player.get("player", player))):
                if isinstance(role := player.get("role"), str):
                    revealed_roles[player_id] = role
    return {
        "day": game.get("day"),
        "engine_phase": game.get("phase"),
        "alive_count": len(alive) if isinstance(alive, list) else None,
        "alive_seats": alive_seats if all(alive_seats) else [],
        "revealed_roles": revealed_roles,
        "votes_from_completed_days": sorted(completed_votes, key=lambda record: record["day"]),
    }


def earlier_public_messages(transcript: list[dict], recent_limit: int, own_seat: int) -> list[dict]:
    """Retrieve up to one older quote per speaker, prioritizing direct questions and claims."""
    if len(transcript) <= recent_limit:
        return []
    mentions_us = re.compile(rf"\bplayer\s*{own_seat}\b", re.IGNORECASE)
    role_claim = re.compile(r"\b(seer|checked|investigated|claim)\b", re.IGNORECASE)
    by_speaker = {}
    for index, message in enumerate(transcript[:-recent_limit]):
        if message["to"] != "everyone" or not message["text"].strip():
            continue
        text = message["text"]
        priority = 2 * bool(mentions_us.search(text)) + bool(role_claim.search(text))
        previous = by_speaker.get(message["from"])
        if previous is None or priority >= previous[0]:
            by_speaker[message["from"]] = (priority, index, message)
    selected = sorted(by_speaker.values(), key=lambda row: (row[0], row[1]), reverse=True)[:16]
    return [message for _, _, message in sorted(selected, key=lambda row: row[1])]


def with_vote_evidence(
    choice: Choice, facts: dict, *, word_limit: int, char_limit: int,
    fit_combined_message: bool = False,
) -> Choice:
    """Let the model select a recorded ballot or tally for Python to quote."""
    evidence = {}
    for day in facts.get("votes_from_completed_days", []):
        number = day["day"]
        for ballot_group in day["by_target"]:
            target = ballot_group["target"]
            if not target.startswith("Player"):
                continue
            count = ballot_group["count"]
            noun = "vote" if count == 1 else "votes"
            evidence[f"D{number}:tally:{target}"] = f"Day {number}: {target} received {count} {noun}."
            for voter in ballot_group["voters"]:
                evidence[f"D{number}:voter:{voter}"] = f"Day {number}: {voter} voted for {target}."

    def build(answer: dict):
        if answer.get("decision") != "send":
            return choice.build(answer)
        reference = answer.get("vote_evidence")
        if reference is not None and (not isinstance(reference, str) or reference not in evidence):
            raise InvalidChoice("vote_evidence must be null or an ID listed in recorded_vote_evidence.")
        text = answer.get("message") or ""
        if isinstance(text, str) and any(
            _PAST_BALLOT_CLAIM.search(sentence)
            for sentence in re.findall(r"[^.!?]+[.!?]?", text)
            if not sentence.endswith("?")
        ):
            raise InvalidChoice("Put exact past ballot claims in vote_evidence and use message for interpretation.")
        if reference is None:
            return choice.build(answer)
        fact = evidence[reference]
        if fit_combined_message:
            return choice.build({**answer, "message": f"{fact} {text}".rstrip()})
        if not str(text).strip():
            return choice.build({**answer, "message": fact})
        message = choice.build(answer)
        available_words = word_limit - len(fact.split())
        available_chars = char_limit - len(fact) - 1
        interpretation = " ".join(message.content.split()[:available_words])[:available_chars].rstrip()
        return SendMessage(f"{fact} {interpretation}".rstrip(), message.recipients)

    return replace(
        choice,
        prompt={
            **choice.prompt,
            "recorded_vote_evidence": evidence,
            "vote_evidence_instructions": (
                "To cite a past ballot or exact vote count, select one evidence ID; Python will quote it "
                "before your message. Use message for your interpretation or question. For future vote "
                "plans or questions about past ballots, speak normally and set vote_evidence to null "
                "unless you also need to cite a record. Do not state past ballots in message."
            ),
        },
        schema=object_schema({
            **choice.schema["properties"],
            "vote_evidence": {"type": ["string", "null"], "enum": [None, *evidence]},
        }, reasoning=False),
        build=build,
    )


def _seat_number(label: str) -> int:
    return int(label.removeprefix("Player")) if label.startswith("Player") else 99
