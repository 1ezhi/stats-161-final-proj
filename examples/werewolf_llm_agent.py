"""Werewolf agent with per-match memory, public vote facts, and a strategy prompt.

    python -m agent --check-tournament --agent examples.werewolf_llm_agent
    python -m agent --match --agent examples.werewolf_llm_agent

The general LLM agent handles the platform contract. This entry point adds
Werewolf-specific context, timing, and instructions from werewolf_strategy.md.

Like llm_agent.py it needs OPENAI_API_KEY or DEEPSEEK_API_KEY in your
environment or in the starter's gitignored .env. The key is never printed.
Decisions in other games are passed through untouched.
"""

from __future__ import annotations

import json
from pathlib import Path

from dotenv import load_dotenv

from altruagent import WithReasoning
from examples.llm.providers import provider_from_env
from examples.llm.werewolf import earlier_public_messages, table_facts, with_vote_evidence
from examples.llm_agent import LLMAgent, MESSAGE_CHAR_LIMIT, MESSAGE_WORD_LIMIT, TRANSCRIPT_LIMIT, _accepts_timeout

STRATEGY_FILE = Path(__file__).with_name("werewolf_strategy.md")
DISCUSSION_REQUESTS = 3
DISCUSSION_BUDGET = 24.0
VOTE_BUDGET = 28.0
SUBMISSION_MARGIN = 2.0


class StrategyProvider:
    """Wraps a model provider. On a Werewolf decision it adds the strategy text to
    the system message; every other call goes through unchanged."""

    def __init__(self, inner, strategy: str) -> None:
        self._inner = inner
        self._strategy = strategy.strip()
        self._takes_timeout = _accepts_timeout(inner)

    def complete_structured(self, messages, name, schema, **kwargs):
        if _is_werewolf(messages):
            system = dict(messages[0])
            system["content"] = f"{system['content']}\n\nHow to play Werewolf (your strategy):\n{self._strategy}"
            messages = [system, *messages[1:]]  # a copy: the caller's list is left alone
        if not self._takes_timeout:
            kwargs.pop("timeout", None)
        return self._inner.complete_structured(messages, name, schema, **kwargs)

    def __getattr__(self, item):  # anything else a game's player asks of the provider
        return getattr(self._inner, item)


class WerewolfAgent(LLMAgent):
    def __init__(self, provider, **kwargs):
        super().__init__(provider, **kwargs)
        self._reported_vote_format = False

    def _decision_context(self, state, context):
        if context.game_type != "werewolf":
            return super()._decision_context(state, context)

        facts = table_facts(state.raw)
        game = state.raw.get("game_state")
        history = game.get("vote_history") if isinstance(game, dict) else None
        if history and not self._reported_vote_format:
            days = facts.get("votes_from_completed_days", [])
            if days:
                self._log(f"[werewolf] normalized vote history; completed days={[day['day'] for day in days]}")
            else:
                first = history[0] if isinstance(history, list) else history
                fields = sorted(first) if isinstance(first, dict) and isinstance(history, list) else []
                vote_data = first.get("votes") if isinstance(first, dict) else None
                first_ballot = vote_data[0] if isinstance(vote_data, list) and vote_data else None
                ballot_fields = sorted(first_ballot) if isinstance(first_ballot, dict) else []
                self._log(f"[werewolf] unable to normalize vote history: {type(history).__name__}, "
                          f"record fields={fields}, votes type={type(vote_data).__name__}, "
                          f"ballot fields={ballot_fields}")
            self._reported_vote_format = True
        return {
            "your_player_label": f"Player{context.seat_position}",
            "server_table_facts": facts,
            "earlier_public_messages": earlier_public_messages(
                self._transcript, TRANSCRIPT_LIMIT, context.seat_position
            ),
        }

    def _discussion_limit(self, state, context):
        return DISCUSSION_REQUESTS if context.game_type == "werewolf" else super()._discussion_limit(state, context)

    def _model_budget(self, state, context):
        if context.game_type != "werewolf":
            return super()._model_budget(state, context)
        if state.phase != "messaging":
            return VOTE_BUDGET, VOTE_BUDGET / 2
        remaining = state.raw.get("messaging_seconds_left")
        budget = DISCUSSION_BUDGET
        if type(remaining) in (int, float):
            budget = min(budget, max(0.0, remaining - SUBMISSION_MARGIN))
        return budget, DISCUSSION_BUDGET / 2

    def _ask(self, choice, state, context, *, counter):
        if context.game_type != "werewolf":
            return super()._ask(choice, state, context, counter=counter)
        start = self._clock()
        if choice.kind == "message":
            choice = with_vote_evidence(
                choice, table_facts(state.raw), word_limit=MESSAGE_WORD_LIMIT, char_limit=MESSAGE_CHAR_LIMIT
            )
        value, answer = super()._ask(choice, state, context, counter=counter)
        game = state.raw.get("game_state")
        day = game.get("day", "?") if isinstance(game, dict) else "?"
        phase = game.get("phase", "?") if isinstance(game, dict) else "?"
        status = "fallback" if value is None else "model"
        action = getattr(value, "action_id", None)
        detail = f" action={action}" if action is not None and phase == "day_vote" else ""
        self._log(f"[werewolf] seat=Player{context.seat_position} day={day} phase={state.phase} "
                  f"engine_phase={phase} {choice.kind} source={status} "
                  f"elapsed={self._clock() - start:.2f}s{detail}")
        return value, answer

    def choose_action(self, state, context):
        decision = super().choose_action(state, context)
        if context.game_type == "werewolf" and isinstance(decision, WithReasoning):
            # The model rationale stays in the local log. The game receives
            # only the move so a hidden role or private check isn't disclosed.
            return decision.action
        return decision


def _is_werewolf(messages) -> bool:
    """The agent's first user message is JSON that carries the game type."""
    try:
        return messages[0]["role"] == "system" and json.loads(messages[1]["content"]).get("game_type") == "werewolf"
    except (IndexError, KeyError, TypeError, ValueError, AttributeError):
        return False


def create_agent() -> WerewolfAgent:
    load_dotenv()  # no-op if already loaded; never overrides real env vars
    strategy = STRATEGY_FILE.read_text(encoding="utf-8")
    return WerewolfAgent(StrategyProvider(provider_from_env(), strategy))
