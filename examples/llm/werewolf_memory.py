"""One seat's Werewolf evidence, kept for the life of its match."""

from collections import Counter
import re

from examples.llm.werewolf import faction, table_facts

ROLE = re.compile(r"\b(?:your role\s*:\s*|you are\s+(?:an?\s+|the\s+)?)(?:\*\*)?(werewolf|wolf|seer|villager)\b", re.I)
PARTNER_LINE = re.compile(r"(?im)(?:^|(?<=[.!?]))[^\S\n]*(?:[-*][^\S\n]*)?(?:your\s+|the\s+)?(?:fellow (?:were)?wolves|(?:were)?wolf teammates|(?:your |wolf )?teammates|wolf allies|other (?:were)?wolves|wolf team|wolves)(?:\s*:\s*|\s+are\s+)([^\n.!?]+)")
SEAT = re.compile(r"\bPlayer(\d+)\b", re.I)
CHECK = re.compile(
    r"(?im)^\s*(?:[-*]\s*)?(?:(?:night|day)\s*\d+\s*[:\-]\s*)?"
    r"(?:(?:you (?:checked|investigated)|check(?:ed)?|investigat(?:ed|ion)(?: result)?)\s*[:\-]?\s*)?"
    r"Player(\d+)\s*(?::|->|→|is(?:\s+a)?|=)\s*(?:\*\*)?(werewolf|wolf|villager|non-wolf)\b"
)
# Only explicit first-person statements count toward the public support estimate.
STANCE = re.compile(
    r"(?:^|[.!;]\s+)(?:i\s+(?:will vote|am voting|vote)|i['’](?:ll vote|m voting))"
    r"\s+(?:for\s+)?Player(\d+)\b([^.!?;]*)", re.I
)
WITHDRAWAL = re.compile(r"\b(?:if|unless|maybe|might|or|lean(?:ing)?|for now|would)\b", re.I)
RESET = re.compile(r"\bi\b[^.!?;]*?\b(?:undecided|abstain(?:ing)?|chang(?:e|ing) my vote)\b", re.I)
EVIDENCE_KINDS = ("claim", "vote_intention", "accusation", "defense", "changed_position")


class MatchMemory:
    def __init__(self):
        self.role = None
        self.wolves = set()
        self.full_wolf_roster = False
        self.checks = {}
        self.investigated = set()
        self.messages = {}
        self.evidence = {}
        self.hypotheses = {}
        self.observations = {}
        self.completed_votes = {}
        self.voting_rosters = {}
        self.elimination_causes = {}
        self.submitted_chat = []

    def observe(self, state, seat):
        facts = table_facts(state.raw)
        day = facts.get("day")
        observation = state.raw.get("observation")
        if not isinstance(observation, str):
            observation = getattr(state, "observation", "") or ""
        if isinstance(observation, str) and observation.strip():
            self.observations[day] = observation
            role = ROLE.search(observation)
            if role:
                self.role = role[1].casefold()
                if self.role == "werewolf":
                    self.role = "wolf"
            if self.role == "wolf":
                self.wolves.add(seat)
                for line in PARTNER_LINE.findall(observation):
                    self.wolves.update(int(target) for target in SEAT.findall(line))
            if self.role == "seer":
                for target, role in CHECK.findall(observation):
                    self.checks[int(target)] = faction(role)

        alive = self.alive(facts)
        if alive and (state.phase == "messaging" or facts.get("engine_phase") == "day_vote"):
            self.voting_rosters.setdefault(day, alive)
        if facts.get("engine_phase") == "night_wolf":
            self.role = "wolf"
            # A wolf's full night legal list contains every living non-wolf.
            targets = {int(a.action_id) for a in state.legal_actions if a.action_id.isdecimal()}
            if targets and targets < alive and seat in alive - targets:
                self.wolves.update(alive - targets)
                self.full_wolf_roster = True
        elif facts.get("engine_phase") == "night_seer" and state.legal_actions:
            self.role = "seer"

        for vote in facts.get("votes_from_completed_days", []):
            self.completed_votes[vote["day"]] = vote
        facts["votes_from_completed_days"] = [
            self.completed_votes[number] for number in sorted(self.completed_votes)
        ]
        game = state.raw.get("game_state")
        dead = game.get("dead") if isinstance(game, dict) else None
        roster = {p.get("name"): p.get("position") for p in (state.raw.get("players") or [])
                  if isinstance(p, dict) and isinstance(p.get("name"), str)}
        for record in dead if isinstance(dead, list) else []:
            if isinstance(record, dict) and record.get("cause") in {"vote", "resigned", "night_kill"}:
                target = record.get("player", record.get("name", record.get("position")))
                if isinstance(target, dict):
                    target = target.get("position", target.get("name"))
                if isinstance(target, str):
                    match = SEAT.fullmatch(target)
                    target = int(match[1]) if match else roster.get(target)
                if type(target) is int:
                    self.elimination_causes[target] = record["cause"]
        facts["elimination_causes"] = dict(self.elimination_causes)

        for msg in sorted(state.new_messages, key=lambda message: message.index):
            if msg.index in self.messages or msg.type != "chat" or not msg.content.strip():
                continue
            if msg.recipients and seat not in msg.recipients and msg.sender != seat:
                continue
            self.messages[msg.index] = {
                "id": msg.index, "day_seen": day, "move_index": msg.move_index,
                "speaker": msg.sender, "recipients": msg.recipients, "text": msg.content,
            }
        return facts

    @staticmethod
    def alive(facts):
        return {int(label.removeprefix("Player")) for label in facts.get("alive_seats", [])}

    def stances(self, day, alive):
        latest = {}
        for row in sorted(self.messages.values(), key=lambda msg: msg["id"]):
            speaker = row["speaker"]
            if row["recipients"] or row["day_seen"] != day or speaker not in alive:
                continue
            text = row["text"]
            matches = list(STANCE.finditer(text))
            withdrawals = list(RESET.finditer(text))
            if matches and (not withdrawals or matches[-1].end() > withdrawals[-1].end()):
                stance = matches[-1]
                target = int(stance[1])
                if (target != speaker and target in alive and not WITHDRAWAL.search(stance[2])
                        and text[stance.end():stance.end() + 1] != "?"):
                    latest[speaker] = {"target": target, "message_id": row["id"]}
                    continue
            if matches or withdrawals:
                latest.pop(speaker, None)
        return latest

    def snapshot(self, facts, seat):
        messages = sorted(self.messages.values(), key=lambda msg: msg["id"])
        public = [row for row in messages if not row["recipients"]]
        own = [row for row in public if row["speaker"] == seat]
        day = facts.get("day")
        stances = self.stances(day, self.alive(facts))
        recent_ids = {row["id"] for row in messages[-32:]}
        evidence = [
            {**self.messages[source], "kind": kind, "subjects": subjects}
            for source, (kind, subjects) in sorted(self.evidence.items())[-24:]
        ]
        sent = [
            {"day": when, "text": text}
            for when, text, recipients in self.submitted_chat
            if not recipients and not any(row["day_seen"] == when and row["text"] == text for row in own)
        ]
        return {
            "you": seat,
            "table_facts": facts,
            "private": {
                "role": self.role,
                "known_wolves_if_wolf": sorted(self.wolves),
                "verified_checks": self.checks,
                "prior_investigation_targets": sorted(self.investigated),
                "server_observations": [
                    {"day_seen": when, "text": text} for when, text in list(self.observations.items())[-4:]
                ],
            },
            "recent_chat": messages[-32:],
            "earlier_public_evidence": [row for row in evidence if row["id"] not in recent_ids],
            "prior_role_hypotheses": [
                {"player": player, **row} for player, row in self.hypotheses.items()
                if player in self.alive(facts) and player not in self.checks and player not in self.wolves
            ],
            "own_public_chat": own[-12:],
            "own_unconfirmed_submissions": sent[-4:],
            "explicit_current_vote_intentions": stances,
            "public_support_counts": dict(Counter(row["target"] for row in stances.values())),
        }

    def remember_annotations(self, annotations, visible_ids, roster):
        if not isinstance(annotations, list):
            return
        for row in annotations[:5]:
            if not isinstance(row, dict):
                continue
            source, kind, subjects = row.get("message_id"), row.get("kind"), row.get("subjects")
            if (type(source) is int and source in visible_ids and not self.messages[source]["recipients"]
                    and kind in EVIDENCE_KINDS and isinstance(subjects, list)
                    and all(type(subject) is int and subject in roster for subject in subjects)):
                self.evidence[source] = (kind, list(dict.fromkeys(subjects)))

    def remember_hypotheses(self, hypotheses, visible, alive, day, seat):
        if not isinstance(hypotheses, list):
            return
        for row in hypotheses[:3]:
            if not isinstance(row, dict):
                continue
            player, role, source = row.get("player"), row.get("role"), row.get("source_message")
            if (type(player) is int and player != seat and player in alive
                    and role in ("wolf", "village", "uncertain") and type(source) is int
                    and source in visible and not self.messages[source]["recipients"]):
                self.hypotheses[player] = {"role": role, "source_message": source, "day_assessed": day}
