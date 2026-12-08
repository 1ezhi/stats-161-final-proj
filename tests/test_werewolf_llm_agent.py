"""Tests for examples/werewolf_llm_agent.py, using a fake model provider (no network, no key)."""

import json
from types import SimpleNamespace

from altruagent import TERMINATE_MESSAGING, Message
import examples.werewolf_llm_agent as mod


class FakeProvider:
    def __init__(self):
        self.calls = []

    def complete_structured(self, messages, name, schema, **kwargs):
        self.calls.append(messages)
        return {"action_id": "3", "reasoning_summary": "Voting for Player3, the most suspected."}


class NoTimeoutProvider:
    """A provider written before `timeout` existed."""

    def __init__(self):
        self.calls = 0

    def complete_structured(self, messages, name, schema):
        self.calls += 1
        return {}


class ChatProvider(FakeProvider):
    def complete_structured(self, messages, name, schema, **kwargs):
        self.calls.append((messages, kwargs))
        return {"decision": "send", "message": "Let's check the recorded votes.", "recipient": None}


def request(game_type):
    return [
        {"role": "system", "content": "BASE INSTRUCTIONS"},
        {"role": "user", "content": json.dumps({"game_type": game_type, "decision": "choose_action"})},
    ]


def vote_state():
    legal = [SimpleNamespace(action_id=str(s), label=f"Vote to eliminate Player{s}", input={}, raw={}) for s in (1, 2, 3)]
    legal.append(SimpleNamespace(action_id="7", label="Abstain", input={}, raw={}))
    return SimpleNamespace(
        phase="moving", legal_actions=legal, new_messages=[], state_version=1,
        raw={"observation": "=== Werewolf ===\nYour role: VILLAGER", "your_position": 0},
    )


def test_strategy_is_added_on_a_werewolf_decision_without_changing_the_callers_list():
    inner = FakeProvider()
    messages = request("werewolf")
    mod.StrategyProvider(inner, "MY STRATEGY").complete_structured(messages, "choose_action", {})
    sent = inner.calls[0][0]["content"]
    assert "BASE INSTRUCTIONS" in sent and "MY STRATEGY" in sent
    assert messages[0]["content"] == "BASE INSTRUCTIONS"  # the caller's copy is untouched


def test_other_games_pass_through_unchanged():
    inner = FakeProvider()
    mod.StrategyProvider(inner, "MY STRATEGY").complete_structured(request("pokemon_vgc_doubles_draft"), "choose_action", {})
    assert inner.calls[0][0]["content"] == "BASE INSTRUCTIONS"


def test_a_timeout_is_dropped_for_a_provider_that_does_not_take_one():
    inner = NoTimeoutProvider()
    mod.StrategyProvider(inner, "S").complete_structured(request("werewolf"), "choose_action", {}, timeout=5.0)
    assert inner.calls == 1


def test_the_agent_sends_the_strategy_file_to_the_model(monkeypatch):
    provider = FakeProvider()
    monkeypatch.setattr(mod, "load_dotenv", lambda: None)
    monkeypatch.setattr(mod, "provider_from_env", lambda: provider)
    agent = mod.create_agent()
    move = agent.choose_action(vote_state(), SimpleNamespace(game_type="werewolf", seat_position=0))
    system = provider.calls[0][0]["content"]
    assert "Never abstain by day" in system  # a line from werewolf_strategy.md
    chosen = move.action if hasattr(move, "action") else move
    assert chosen.action_id == "3"


def test_day_two_model_receives_correct_tally_alongside_conflicting_chat():
    names = [f"Lezhi Li (Player{i}, Self-hosted)" for i in range(14)]
    state = vote_state()
    state.raw.update(
        players=[{"name": name, "position": i} for i, name in enumerate(names)],
        game_state={
            "day": 2,
            "phase": "day_vote",
            "alive": names[2:],
            "dead": [{"name": names[0], "role": "villager"}, {"name": names[1], "role": "seer"}],
            "vote_history": [{"day": 1, "votes": {
                name: names[7] if i in (0, 4, 5) else names[0] for i, name in enumerate(names)
            }}],
        },
    )
    # Include an early accusation, a private older message, and a false tally
    # from recent public chat. Only the official ballots determine the facts.
    lines = [
        Message.from_dict({"index": 1, "sender": 7, "content": "Player4, why did you change your target?"}),
        Message.from_dict({"index": 2, "sender": 2, "recipients": [4], "content": "Private wolf plan."}),
        *[Message.from_dict({"index": i, "sender": 13, "content": "Five people voted for Player7."})
          for i in range(3, 34)],
    ]
    state.raw["your_position"] = 4
    state.new_messages = lines
    provider = FakeProvider()
    agent = mod.WerewolfAgent(provider)
    move = agent.choose_action(state, SimpleNamespace(game_type="werewolf", seat_position=4))
    payload = json.loads(provider.calls[0][1]["content"])
    facts = payload["server_table_facts"]
    assert facts["votes_from_completed_days"] == [{"day": 1, "by_target": [
        {"target": "Player0", "count": 11, "voters": [f"Player{i}" for i in (1, 2, 3, 6, 7, 8, 9, 10, 11, 12, 13)]},
        {"target": "Player7", "count": 3, "voters": ["Player0", "Player4", "Player5"]},
    ]}]
    assert facts["revealed_roles"] == {"Player0": "villager", "Player1": "seer"}
    assert facts["alive_count"] == 12
    older_quotes = [message["text"] for message in payload["earlier_public_messages"]]
    assert "Player4, why did you change your target?" in older_quotes
    assert "Private wolf plan." not in older_quotes
    assert payload["recent_messages"][-1]["text"] == "Five people voted for Player7."
    assert move.action_id == "3"  # Submit the action without a spectator-visible rationale.


def test_vote_facts_leave_an_unrecognized_day_unreported():
    payload = {
        "players": [{"position": 0, "name": "A"}, {"position": 1, "name": "B"}],
        "game_state": {"vote_history": [
            {"day": 1, "votes": [{"voter": "A", "target": "B"}, {"voter": "B", "target": None}]},
            {"day": 2, "votes": {"A": "missing", "B": "A"}},
        ]},
    }
    assert mod.table_facts(payload)["votes_from_completed_days"] == [{"day": 1, "by_target": [
        {"target": "Player1", "count": 1, "voters": ["Player0"]},
        {"target": "No target recorded", "count": 1, "voters": ["Player1"]},
    ]}]


def test_werewolf_discussion_has_three_opportunities_and_honors_window_clock():
    state = vote_state()
    state.phase = "messaging"
    state.raw["messaging_seconds_left"] = 8
    provider = ChatProvider()
    agent = mod.WerewolfAgent(provider, clock=lambda: 0.0)
    context = SimpleNamespace(game_type="werewolf", seat_position=0)
    for _ in range(3):
        assert agent.choose_message(state, context).content == "Let's check the recorded votes."
    assert agent.choose_message(state, context) is TERMINATE_MESSAGING
    assert [kwargs["timeout"] for _, kwargs in provider.calls] == [6.0, 6.0, 6.0]

    state.state_version += 1
    state.raw["messaging_seconds_left"] = 4
    assert agent.choose_message(state, context) is TERMINATE_MESSAGING
    assert len(provider.calls) == 3


def test_chat_retries_false_vote_claim_and_renders_verified_ballot():
    state = vote_state()
    state.phase = "messaging"
    state.raw.update(
        players=[{"position": i, "name": f"Player{i}"} for i in range(4)],
        game_state={"day": 2, "phase": "day_vote",
                    "vote_history": [{"day": 1, "votes": {"Player3": "Player1"}}]},
    )
    replies = iter([
        {"decision": "send", "message": "Player3 voted for Player2 three times.", "recipient": None,
         "vote_evidence": None},
        {"decision": "send", "message": "What made you choose that target?", "recipient": None,
         "vote_evidence": "D1:voter:Player3"},
    ])
    seen = []

    class BallotProvider:
        def complete_structured(self, messages, name, schema, **kwargs):
            seen.append(json.loads(messages[1]["content"]))
            return next(replies)

    agent = mod.WerewolfAgent(BallotProvider())
    result = agent.choose_message(state, SimpleNamespace(game_type="werewolf", seat_position=0))
    assert len(seen) == 2
    assert seen[0]["your_player_label"] == "Player0"
    assert result.content == "Day 1: Player3 voted for Player1. What made you choose that target?"
