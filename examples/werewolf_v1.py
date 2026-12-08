"""Standalone Werewolf V1 entry point for the starter runner."""

from dataclasses import replace
import json
import os
from pathlib import Path
import re
import time

from dotenv import load_dotenv

from altruagent import TERMINATE_MESSAGING, SendMessage
from examples.llm.base import InvalidChoice, object_schema
from examples.llm.providers import ProviderError, provider_from_env
from examples.llm.werewolf import CHECK_CLAIM, PLAIN_CHECK, faction, with_vote_evidence
from examples.llm.werewolf_memory import EVIDENCE_KINDS, MatchMemory
from examples.llm.werewolf_scores import ScoreWeights, role_scores
from examples.llm_agent import (
    MESSAGE_CHAR_LIMIT,
    MESSAGE_WORD_LIMIT,
    _accepts_timeout,
    _discrete_choice,
    _message_choice,
)

STRATEGY = Path(__file__).with_name("werewolf_v1_strategy.md")
REVIEW_TOPICS = ("parity", "vote_viability", "teammate_exposure", "seer_disclosure", "public_consistency",
                 "night_target", "investigation_value")
# Issues the supplied state settles on its own; the rest must cite a public quote.
RULE_GROUNDED = ("parity", "seer_disclosure", "night_target", "investigation_value")
ANNOTATIONS = {
    "type": "array",
    "items": object_schema({
        "message_id": {"type": "integer"},
        "kind": {"type": "string", "enum": list(EVIDENCE_KINDS)},
        "subjects": {"type": "array", "items": {"type": "integer"}},
    }, reasoning=False),
}

HYPOTHESES = {
    "type": "array",
    "items": object_schema({
        "player": {"type": "integer"},
        "role": {"type": "string", "enum": ["wolf", "village", "uncertain"]},
        "source_message": {"type": "integer"},
    }, reasoning=False),
}


def fit_discussion_message(text: str) -> str:
    if len(text) <= MESSAGE_CHAR_LIMIT and len(text.split()) <= MESSAGE_WORD_LIMIT:
        return text

    complete = ""
    for boundary in re.finditer(r"""[.!?]+["'”’)]*(?=\s|$)""", text):
        candidate = text[:boundary.end()]
        if len(candidate) > MESSAGE_CHAR_LIMIT or len(candidate.split()) > MESSAGE_WORD_LIMIT:
            break
        complete = candidate
    if complete:
        return complete
    raise InvalidChoice(
        f"Rewrite your main point as a complete sentence within "
        f"{MESSAGE_WORD_LIMIT} words and {MESSAGE_CHAR_LIMIT} characters."
    )


def endgame(memory, facts, raw):
    alive = memory.alive(facts)
    if len(alive) < 3:
        return []
    known_wolves = memory.wolves | {seat for seat, team in memory.checks.items() if team == "wolf"}
    known_village = {seat for seat, team in memory.checks.items() if team == "village"}
    lower = max(1, len(known_wolves & alive))
    upper = min((len(alive) - 1) // 2, len(alive - known_village))
    if memory.role == "wolf" and memory.full_wolf_roster:
        lower = upper = len(memory.wolves & alive)
    else:
        game = raw.get("game_state") or {}
        initial = game.get("initial_wolf_count") if isinstance(game, dict) else None
        if type(initial) is int:
            exact = initial - sum(faction(role) == "wolf" for role in facts.get("revealed_roles", {}).values())
            if lower <= exact <= upper:
                lower = upper = exact

    def result(wolves, village):
        if wolves == 0:
            return "village_wins"
        if wolves >= village:
            return "wolves_win"
        if wolves == village - 1:
            return "wolves_reach_parity_if_next_night_eliminates_villager"
        return "game_continues"

    return [{
        "wolves_alive_if": wolves,
        "village_alive_if": len(alive) - wolves,
        "if_vote_eliminates_wolf": result(wolves - 1, len(alive) - wolves),
        "if_vote_eliminates_village": result(wolves, len(alive) - wolves - 1),
        "if_no_vote_elimination_before_stall_rule": result(wolves, len(alive) - wolves),
    } for wolves in range(lower, upper + 1) if 0 < wolves < len(alive) - wolves]


class WerewolfV1:
    terminate_on_chat_quota = True

    def __init__(self, provider, *, review=True, log=print, clock=time.monotonic, weights=None):
        self.provider = provider
        self.takes_timeout = _accepts_timeout(provider)
        self.strategy = STRATEGY.read_text(encoding="utf-8")
        self.review = review
        self.log = log
        self.clock = clock
        self.weights = ScoreWeights() if weights is None else weights
        self.memory = MatchMemory()
        self.reviewed = set()
        self.chat_calls = {}
        self.closed_days = set()
        self.pending_investigation = None

    def scores(self, facts, seat):
        return role_scores(self.memory, facts, seat, self.weights)

    def choose_action(self, state, context):
        if not state.legal_actions:
            raise InvalidChoice("The server requested a Werewolf move without legal actions.")
        self.pending_investigation = None
        facts = {}
        rows = {}
        try:
            facts = self.memory.observe(state, context.seat_position)
            rows = self.scores(facts, context.seat_position)
            chosen = self.decide(
                _discrete_choice(state.legal_actions), state, context, facts, seconds=24, rows=rows,
            )
        except Exception as exc:
            self.log(f"[werewolf-v1] action degraded ({type(exc).__name__})")
            chosen = None
        if chosen is None:
            try:
                chosen = self.fallback(state, facts, context.seat_position, rows)
            except Exception as exc:
                self.log(f"[werewolf-v1] scoring fallback degraded ({type(exc).__name__})")
                chosen = next(
                    (action for action in state.legal_actions if (action.label or "").casefold() != "abstain"),
                    state.legal_actions[0],
                )
        phase = facts.get("engine_phase")
        self.pending_investigation = (
            int(chosen.action_id) if phase == "night_seer" and chosen.action_id.isdecimal() else None
        )
        return chosen

    def on_action_result(self, result, context):
        accepted = not result.get("error") and all(result.get(key) is not False for key in ("success", "accepted"))
        if self.pending_investigation is not None and accepted:
            self.memory.investigated.add(self.pending_investigation)
        self.pending_investigation = None

    def choose_message(self, state, context):
        try:
            return self._choose_message(state, context)
        except Exception as exc:
            self.log(f"[werewolf-v1] discussion ended ({type(exc).__name__})")
            return TERMINATE_MESSAGING

    def _choose_message(self, state, context):
        facts = self.memory.observe(state, context.seat_position)
        round_id = facts.get("day") or state.state_version
        used = self.chat_calls.get(round_id, 0)
        if round_id in self.closed_days or used >= 4:
            return TERMINATE_MESSAGING
        time_left = state.raw.get("messaging_seconds_left")
        seconds = min(22, time_left - 2) if type(time_left) in (int, float) else 22
        if seconds < 3:
            return TERMINATE_MESSAGING
        self.chat_calls[round_id] = used + 1
        choice = self.message_choice(state, facts, context.seat_position, 3 - used)
        message = self.decide(choice, state, context, facts, seconds=seconds)
        if message is None or message is TERMINATE_MESSAGING:
            self.closed_days.add(round_id)
            return TERMINATE_MESSAGING
        self.memory.submitted_chat.append((facts.get("day"), message.content, message.recipients))
        self.log(f"[werewolf-v1] day={facts.get('day')} chat to={'private teammate' if message.recipients else 'table'}")
        return message

    def message_choice(self, state, facts, seat, requests_left):
        choice = with_vote_evidence(
            _message_choice(state, requests_left=requests_left, fit_message=fit_discussion_message), facts,
            word_limit=MESSAGE_WORD_LIMIT, char_limit=MESSAGE_CHAR_LIMIT,
            fit_combined_message=True,
        )
        recipients = sorted((self.memory.wolves & self.memory.alive(facts)) - {seat}) if (
            self.memory.role == "wolf"
        ) else []
        recipient_keys = {str(target): target for target in recipients}
        revealable = {
            str(target): team for target, team in self.memory.checks.items()
            if target in self.memory.alive(facts)
        } if self.memory.role == "seer" else {}

        def build(answer):
            reveal = answer.get("reveal_check")
            ballot = answer.get("vote_evidence")
            message = answer.get("message")
            if message is None and (reveal is not None or ballot is not None):
                message = ""
            if not isinstance(message, str):
                raise InvalidChoice("Use message text, or an empty string to end discussion.")
            message = message.strip()
            if not message and reveal is None and ballot is None:
                return TERMINATE_MESSAGING
            recipient = answer.get("recipient")
            if isinstance(recipient, str):
                recipient = recipient_keys.get(recipient, recipient)
            if recipient is not None and (type(recipient) is not int or recipient not in recipients):
                raise InvalidChoice("Private chat must go to a verified living teammate.")
            if type(reveal) is int:
                reveal = str(reveal)
            if recipient is None and CHECK_CLAIM.search(message):
                plain = PLAIN_CHECK.match(message)
                if (plain is None or faction(plain[2]) != revealable.get(plain[1])
                        or reveal not in (None, plain[1]) or CHECK_CLAIM.search(message[plain.end():])):
                    raise InvalidChoice(
                        "Use a seat key from revealable_seer_checks in reveal_check. "
                        "Keep all seer claims out of message. If no check is listed, send an ordinary message."
                    )
                reveal = plain[1]
                message = message[plain.end():].strip()
            if reveal is not None:
                if not isinstance(reveal, str) or reveal not in revealable or recipient is not None:
                    raise InvalidChoice("Use a listed seer check and broadcast it.")
                noun = "wolf" if revealable[reveal] == "wolf" else "villager"
                message = f"I am the seer. I checked Player{reveal}: {noun}. {message}"
            built = choice.build({**answer, "decision": "send", "message": message, "recipient": recipient})
            if any(
                day == facts.get("day") and text.casefold() == built.content.casefold() and to == built.recipients
                for day, text, to in self.memory.submitted_chat
            ):
                raise InvalidChoice("This message was already submitted today. Advance the discussion or end.")
            return built

        return replace(
            choice,
            prompt={
                **choice.prompt,
                "instructions": (
                    "To speak, supply message text, one verified reveal_check, or one recorded vote_evidence ID. "
                    "To end your part of the discussion, use message=\"\" and null for the other message fields. "
                    "Use recipient=null for public speech. Only seats in private_recipient_options "
                    "may receive a private message. Aim for 20–30 words in one or two complete sentences. "
                    "Put your main point or question first, then give one concrete reason if needed. "
                    f"The final message must fit {MESSAGE_WORD_LIMIT} words and {MESSAGE_CHAR_LIMIT} characters, "
                    "including any automatically inserted ballot or seer result. "
                    f"You have at most {requests_left} more "
                    "opportunities to speak after this one. Other players may be lying."
                ),
                "private_recipient_options": recipients,
                "revealable_seer_checks": revealable,
                "reveal_instruction": (
                    "To disclose a check, set reveal_check to its exact listed "
                    "seat key as a JSON string. Use message only for your follow-up. "
                    "If no verified check is listed, use null and make no seer claim."
                ),
            },
            schema=object_schema({
                "message": choice.schema["properties"]["message"],
                "vote_evidence": choice.schema["properties"]["vote_evidence"],
                "recipient": {"type": ["integer", "null"], "enum": [None, *recipients]},
                "reveal_check": {"type": ["string", "null"], "enum": [None, *revealable]},
            }, reasoning=False),
            build=build,
        )

    @staticmethod
    def _targets(choice):
        return [int(row["action_id"]) for row in choice.prompt["legal_actions"] if row["action_id"].isdecimal()]

    def review_topics(self, choice, facts, snapshot, seat):
        alive = self.memory.alive(facts)
        support = snapshot["public_support_counts"]
        rows = snapshot["role_scores"]
        phase = facts.get("engine_phase")
        if choice.kind == "choose_action" and phase == "day_vote":
            topics = []
            parity_risk = any(
                row[outcome].startswith(("wolves_win", "wolves_reach_parity"))
                for row in snapshot["endgame_if"]
                for outcome in ("if_vote_eliminates_village", "if_no_vote_elimination_before_stall_rule")
            )
            if parity_risk or (
                self.memory.full_wolf_roster and 0 < len(alive) <= 2 * len(self.memory.wolves & alive) + 2
            ):
                topics.append("parity")
            partners = (alive & self.memory.wolves) - {seat}
            if self.memory.role == "wolf" and any(support.get(p, 0) >= 2 for p in partners):
                topics.append("teammate_exposure")
            if topics:
                return [*topics, "vote_viability", "public_consistency"]
        if choice.kind == "choose_action" and phase == "night_wolf" and self.memory.role == "wolf":
            # The kill is a coin flip only when two targets look equally costly to leave alive.
            targets = self._targets(choice)
            rivals = [target for target in targets if rows.get(target, {}).get("claimed_seer")]
            loud = [target for target in targets if rows.get(target, {}).get("pressure_on_pack", 0) >= 2]
            wins_tonight = any(row["if_no_vote_elimination_before_stall_rule"].startswith("wolves_reach_parity")
                               for row in snapshot["endgame_if"])
            if len(rivals) >= 2 or len(loud) >= 2 or wins_tonight:
                return ["night_target", *(["parity"] if wins_tonight else [])]
        if choice.kind == "choose_action" and phase == "night_seer" and self.memory.role == "seer":
            fresh = [target for target in self._targets(choice)
                     if target not in self.memory.investigated | set(self.memory.checks)]
            if any(rows.get(target, {}).get("claimed_seer") for target in fresh):
                return ["investigation_value"]
            ranked = sorted((rows.get(target, {}).get("suspicion", 0.0) for target in fresh), reverse=True)
            if len(ranked) >= 2 and ranked[0] - ranked[1] < abs(self.weights.leaning_wolf):
                return ["investigation_value"]
        if choice.kind == "message" and self.memory.role == "seer" and (
            any(self.memory.checks.get(p) == "wolf" for p in alive)
            or (self.memory.checks and (support.get(seat, 0) >= 2 or 0 < len(alive) <= 5))
        ):
            return ["seer_disclosure", "parity", "public_consistency"]
        return []

    def decide(self, choice, state, context, facts, *, seconds, rows=None):
        deadline = self.clock() + seconds
        seat = context.seat_position
        snapshot = self.memory.snapshot(facts, seat)
        snapshot["role_scores"] = rows if rows is not None else self.scores(facts, seat)
        snapshot["endgame_if"] = endgame(self.memory, facts, state.raw)
        payload = {**choice.prompt, **snapshot, "request_type": choice.kind}
        system = self.strategy
        if choice.kind == "choose_action":
            system += "\nThe reasoning_summary stays local. Give the decisive evidence briefly."
        system += (
            "\nUse role_hypotheses for up to three changed guesses about unknown living players, "
            "each citing a public quote ID. These are uncertain. Use an empty list if nothing changed."
            "\nrole_scores is a computed estimate: suspicion rises with evidence that a seat is a wolf. "
            "Trust its verified rows over your own guess, treat the rest as a starting point, and say "
            "which reason you are relying on. You may disagree with it when the quotes justify it."
        )
        schema = object_schema({
            **choice.schema["properties"], "evidence_updates": ANNOTATIONS, "role_hypotheses": HYPOTHESES,
        }, reasoning=False)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(payload)}]
        # engine_phase keeps a night review from using up the same day's vote review.
        review_key = (facts.get("day") or state.state_version, choice.kind, facts.get("engine_phase"))
        topics = self.review_topics(choice, facts, snapshot, seat) if (
            self.review and self.takes_timeout and review_key not in self.reviewed and seconds >= 12
        ) else []
        # Time for the reviewer is reserved only on the first primary attempt.
        budget = min(9, seconds / 2) if topics else min(12, seconds)
        log_context = f"day={facts.get('day')} {choice.kind}"
        value, answer, correction = self.ask(
            choice, messages, schema, min(deadline, self.clock() + budget), "v1_primary", log_context,
        )
        if value is None and deadline - self.clock() >= 3:
            instruction = "Return one complete JSON object matching the schema, without Markdown. Use only legal options."
            if correction:
                instruction += f" Validation failed: {correction}"
            if choice.kind == "message":
                instruction += (
                    " Use only ordinary discussion in message. To reveal a verified result, put its listed key "
                    "in reveal_check. If no key is available, set reveal_check to null."
                )
            retry_messages = [*messages, {"role": "user", "content": instruction}]
            value, answer, _ = self.ask(choice, retry_messages, schema, deadline, "v1_retry", log_context)
        if value is None:
            self.log(f"[werewolf-v1] day={facts.get('day')} {choice.kind} fallback")
            return None

        visible = {row["id"] for row in snapshot["recent_chat"]}
        roster = {p.get("position") for p in state.raw.get("players") or [] if isinstance(p, dict)}
        self.memory.remember_annotations(answer.get("evidence_updates"), visible, roster)
        visible.update(row["id"] for row in snapshot["earlier_public_evidence"])
        self.memory.remember_hypotheses(answer.get("role_hypotheses"), visible, self.memory.alive(facts),
                                         facts.get("day"), seat)
        reason = answer.get("reasoning_summary")
        if topics and deadline - self.clock() >= 4:
            self.reviewed.add(review_key)
            value, review_reason = self.review_decision(choice, payload, value, topics, visible, deadline, log_context)
            if review_reason is not None:
                reason = review_reason
        action = getattr(value, "action_id", None)
        if action is not None:
            summary = " ".join(reason.split())[:250] if isinstance(reason, str) else ""
            self.log(
                f"[werewolf-v1] day={facts.get('day')} phase={facts.get('engine_phase')} "
                f"action={action} label={value.label!r} reason={summary!r}"
            )
        return value

    def review_decision(self, choice, payload, primary, topics, visible, deadline, log_context):
        schema = object_schema({
            **choice.schema["properties"],
            "review_issue": {"type": ["string", "null"], "enum": [None, *REVIEW_TOPICS]},
            "source_message": {"type": ["integer", "null"]},
            "review_note": {"type": "string"},
        }, reasoning=False)
        messages = [{
            "role": "system",
            "content": self.strategy + (
                "\nIndependently select your best decision. You are the reviewer and do not see the primary answer. "
                "Set review_issue only when overlooking this specific issue could materially worsen the result. "
                "For vote viability, teammate exposure or public consistency, identify a relevant visible chat "
                "message by ID. For parity or seer disclosure cite the supplied rule or verified check in "
                "review_note. For night_target or investigation_value cite the role_scores or endgame_if rows "
                "that make another legal choice better; the kill and the check are hidden actions, so no quote "
                "is needed."
            ),
        }, {"role": "user", "content": json.dumps({**payload, "review_focus": topics})}]
        alternative, answer, _ = self.ask(
            choice, messages, schema, min(deadline, self.clock() + 7), "v1_review", log_context,
        )
        if alternative is not None:
            issue, source, note = answer.get("review_issue"), answer.get("source_message"), answer.get("review_note")
            grounded = issue in RULE_GROUNDED or (
                type(source) is int and source in visible and not self.memory.messages[source]["recipients"]
            )
            changed = alternative != primary
            if isinstance(alternative, SendMessage) and isinstance(primary, SendMessage):
                changed = (alternative.content, alternative.recipients) != (primary.content, primary.recipients)
            if issue == "seer_disclosure":
                old_reveal = isinstance(primary, SendMessage) and bool(CHECK_CLAIM.search(primary.content))
                new_reveal = isinstance(alternative, SendMessage) and bool(CHECK_CLAIM.search(alternative.content))
                grounded = grounded and old_reveal != new_reveal
            if issue in topics and grounded and changed and isinstance(note, str) and note.strip():
                self.log(f"[werewolf-v1] review changed {choice.kind} issue={issue}")
                return alternative, note
        self.log(f"[werewolf-v1] review kept {choice.kind}")
        return primary, None

    def ask(self, choice, messages, schema, deadline, name, log_context):
        timeout = deadline - self.clock()
        if timeout < 2:
            return None, None, None
        kwargs = {"timeout": timeout} if self.takes_timeout else {}
        prefix = f"[werewolf-v1] {log_context} {name}"
        try:
            answer = self.provider.complete_structured(messages, name, schema, **kwargs)
            if self.clock() >= deadline:
                self.log(f"{prefix} deadline exceeded")
                return None, None, None
            if not isinstance(answer, dict):
                raise InvalidChoice("Return a JSON object.")
            if choice.kind == "choose_action":
                action_id = answer.get("action_id")
                if type(action_id) is int:
                    action_id = str(action_id)
                if not isinstance(action_id, str) or action_id not in schema["properties"]["action_id"]["enum"]:
                    raise InvalidChoice("Use an action_id string from legal_actions.")
                answer = {**answer, "action_id": action_id}
            return choice.build(answer), answer, None
        except ProviderError as exc:
            self.log(f"{prefix} ProviderError: {exc}")
            return None, None, None
        except InvalidChoice as exc:
            reason = str(exc)
            self.log(f"{prefix} InvalidChoice: {reason}")
            return None, None, reason
        except Exception as exc:
            self.log(f"{prefix} request failed ({type(exc).__name__})")
            return None, None, None

    def fallback(self, state, facts, seat, rows=None):
        """Pick a legal move with no model answer, on the same scores the model saw.

        Each phase gets its own objective: the village votes for a suspected
        wolf, wolves avoid voting for teammates and kill threats to the pack,
        and the seer prioritizes informative checks.
        """
        rows = self.scores(facts, seat) if rows is None else rows
        phase = facts.get("engine_phase")
        stances = self.memory.stances(facts.get("day"), self.memory.alive(facts))
        support = {}
        for speaker, row in stances.items():
            target = row["target"]
            support[target] = support.get(target, 0) + (2 if speaker == seat else 1)

        def value(action):
            if (action.label or "").casefold() == "abstain":
                return -100.0
            target = int(action.action_id) if action.action_id.isdecimal() else None
            row = rows.get(target, {})
            suspicion = row.get("suspicion", 0.0)
            if phase == "night_seer":
                rival = bool(row.get("claimed_seer")) and target not in self.memory.checks
                uninvestigated = target not in self.memory.investigated | set(self.memory.checks)
                return (20 if uninvestigated else 0) + (6 if rival else 0) + suspicion
            if phase == "night_wolf":
                return ((12 if row.get("claimed_seer") else 0) + (6 if row.get("verified") == "village" else 0)
                        + 4 * row.get("pressure_on_pack", 0) + 2 * row.get("current_support", 0)
                        + row.get("public_statements", 0))
            return ((-20 if row.get("verified") == "village" else 0)
                    + (20 if row.get("verified") == "wolf" else 0) + suspicion + 0.5 * support.get(target, 0))

        candidates = state.legal_actions
        if phase == "day_vote" and self.memory.role == "wolf":
            teammates = {str(target) for target in self.memory.wolves}
            candidates = [action for action in candidates if action.action_id not in teammates] or candidates
        return max(candidates, key=value)


def create_agent():
    load_dotenv()
    review = os.getenv("WEREWOLF_V1_REVIEW", "1").strip().casefold() not in {"0", "false", "no", "off"}
    return WerewolfV1(provider_from_env(), review=review, weights=ScoreWeights.from_env())
