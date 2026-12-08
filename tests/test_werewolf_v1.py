"""V1 decision scenarios with scripted completions and the starter runner."""

import json

import pytest

from altruagent import DecisionContext, GameState, TERMINATE_MESSAGING
from altruagent.runner import run_game
from examples.llm.providers import ProviderError
from examples.werewolf_v1 import WerewolfV1
from test_runner import FakeMCPGameSession

CONTEXT = DecisionContext("session-1", None, "werewolf", "agent-0", 0)


class Provider:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.calls = []

    def complete_structured(self, messages, name, schema, *, timeout=None):
        self.calls.append((name, json.loads(messages[1]["content"]), timeout))
        answer = next(self.answers)
        if isinstance(answer, Exception):
            raise answer
        return answer() if callable(answer) else answer


def state(*, day=1, phase="moving", subphase="day_vote", alive=range(7), observation=None,
          chat=(), votes=(), actions=None, seconds=90, terminal=False, seat=0):
    if actions is None:
        actions = [target for target in alive if target != seat] if phase == "moving" else []
    return GameState.from_mcp_state({
        "session_id": "session-1", "game_type": "werewolf",
        "phase": phase, "is_current_actor": phase == "moving", "state_version": day * 10,
        "is_terminal": terminal, "observation": observation or "Your role: villager",
        "your_position": seat, "messaging_seconds_left": seconds,
        "players": [{"position": i, "name": f"Player{i}"} for i in range(14)],
        "game_state": {"day": day, "alive": list(alive), "phase": subphase, "vote_history": list(votes)},
        "legal_actions": {"actions": [
            {"action_id": str(seat), "label": "Abstain" if seat == 14 else f"Player{seat}"} for seat in actions
        ]},
        "new_messages": list(chat),
    })


def chat(index, speaker, content, recipients=()):
    return {"seq": index, "sender": speaker, "content": content, "recipients": list(recipients)}


def move(target, **extra):
    return {"action_id": str(target), "reasoning_summary": "Private tactical rationale.",
            "evidence_updates": [], **extra}


def message(text="", *, reveal=None, recipient=None, **extra):
    return {"message": text, "recipient": recipient, "reveal_check": reveal,
            "vote_evidence": None, "evidence_updates": [], **extra}


def test_cross_day_memory_keeps_source_and_separates_intentions_from_ballots():
    source = chat(1, 1, "I will vote for Player2.")
    own = chat(2, 0, "I'll vote for Player2.")
    provider = Provider(move(
        2,
        evidence_updates=[{"message_id": 1, "kind": "vote_intention", "subjects": [2]}],
        role_hypotheses=[{"player": 1, "role": "wolf", "source_message": 1}],
    ), move(1))
    bot = WerewolfV1(provider, review=False)
    bot.choose_action(state(chat=[source, own]), CONTEXT)
    votes = [{"day": 1, "votes": {"Player1": "Player3", "Player0": "Player2"}}]
    new_chat = [chat(i, 3, "Let's talk.") for i in range(3, 37)]
    bot.choose_action(state(day=2, chat=[source, *new_chat], votes=votes), CONTEXT)
    payload = provider.calls[-1][1]
    assert payload["own_public_chat"][0]["id"] == 2
    assert payload["earlier_public_evidence"][0]["text"] == source["content"]
    assert payload["explicit_current_vote_intentions"] == {}
    assert payload["prior_role_hypotheses"] == [
        {"player": 1, "role": "wolf", "source_message": 1, "day_assessed": 1}
    ]
    assert payload["table_facts"]["votes_from_completed_days"][0]["by_target"][1]["target"] == "Player3"


@pytest.mark.parametrize("review,expected,calls", [(False, "1", 1), (True, "2", 2)])
def test_blind_endgame_reviewer_can_change_a_legal_vote(review, expected, calls):
    provider = Provider(move(1), move(2, review_issue="parity", source_message=None,
                                      review_note="A village elimination reaches parity."))
    bot = WerewolfV1(provider, review=review)
    result = bot.choose_action(state(alive=range(5)), CONTEXT)
    assert result.action_id == expected
    assert len(provider.calls) == calls
    if review:
        name, payload, timeout = provider.calls[1]
        assert name == "v1_review"
        assert "primary" not in payload and timeout <= 7
        assert payload["endgame_if"][1]["if_vote_eliminates_village"] == "wolves_win"


@pytest.mark.parametrize("alternative", [
    ProviderError("timed out"),
    move(99, review_issue="parity", review_note="Illegal target."),
    move(2, review_issue="vote_viability", source_message=999, review_note="Unknown quote."),
])
def test_review_failure_keeps_primary(alternative):
    provider = Provider(move(1), alternative)
    assert WerewolfV1(provider).choose_action(state(alive=range(5)), CONTEXT).action_id == "1"


def test_bussing_reviewer_runs_early_only_with_public_support_and_fresh_evidence():
    observation = "Your role: WOLF\nYour fellow wolves: Player2"
    provider = Provider(move(1), move(2, review_issue="teammate_exposure", source_message=3,
                                      review_note="Two living players advocate the exposed teammate."))
    bot = WerewolfV1(provider)
    talk = [
        chat(1, 3, "I will vote for Player2."),
        chat(2, 4, "I will vote for Player2 if they claim."),
        chat(3, 5, "I am voting for Player2."),
    ]
    assert bot.choose_action(state(observation=observation, chat=talk), CONTEXT).action_id == "2"
    assert provider.calls[1][1]["public_support_counts"] == {"2": 2}


def test_seer_review_can_reveal_a_real_check_and_bad_check_cannot_be_sent():
    observation = "Your role: SEER\nInvestigation result: Player2 is a werewolf"
    provider = Provider(message(), message(reveal="2", review_issue="seer_disclosure",
                                          source_message=None, review_note="Verified living wolf."))
    result = WerewolfV1(provider).choose_message(state(phase="messaging", observation=observation), CONTEXT)
    assert "I checked Player2: wolf." in result.content and result.recipients == []
    bad = Provider(message(reveal="3"), message("I checked Player3: wolf."))
    result = WerewolfV1(bad, review=False).choose_message(state(phase="messaging", observation=observation), CONTEXT)
    assert result is TERMINATE_MESSAGING


def test_short_discussion_clock_skips_review_and_drops_late_reply():
    now = [0.]

    def reply():
        now[0] = 8
        return message("A late answer.")

    provider = Provider(reply)
    bot = WerewolfV1(provider, clock=lambda: now[0])
    result = bot.choose_message(state(phase="messaging", seconds=8,
                                      observation="Your role: seer\nPlayer2: wolf"), CONTEXT)
    assert result is TERMINATE_MESSAGING
    assert [timeout for _, _, timeout in provider.calls] == [6]


def test_runner_plays_through_night_discussion_and_vote_without_public_rationale():
    seer = "Your role: seer"
    checked = seer + "\nPlayer2: wolf"
    game = FakeMCPGameSession().queue_state(
        state(subphase="night_seer", observation=seer),
        state(phase="messaging", observation=checked),
        state(observation=checked),
        state(terminal=True),
    ).queue_play_action({}, {}).queue_send_message({"phase": "moving"}).queue_result({"your_return": 1})
    provider = Provider(move(2), message("Please consolidate here.", reveal="2"), move(2))
    bot = WerewolfV1(provider, review=False)
    result = run_game(game, CONTEXT, bot)
    assert result.is_terminal
    assert bot.memory.investigated == {2}
    assert game.send_message_calls[0]["content"].startswith("I am the seer.")
    assert [call["action_id"] for call in game.play_action_calls] == ["2", "2"]
    assert all(call.get("reasoning_summary") is None for call in game.play_action_calls)


def test_model_failure_uses_known_wolf_at_seat_seven_over_abstain():
    provider = Provider(ProviderError("unavailable"), ProviderError("unavailable"))
    bot = WerewolfV1(provider, review=False)
    result = bot.choose_action(state(alive=range(14), observation="Your role: seer\nPlayer7: wolf",
                                     actions=[2, 7, 14]), CONTEXT)
    assert result.action_id == "7"


def test_wolf_vote_fallback_avoids_a_verified_teammate():
    provider = Provider(ProviderError("unavailable"), ProviderError("unavailable"))
    bot = WerewolfV1(provider, review=False)
    result = bot.choose_action(state(observation="Your role: wolf\nYour fellow wolves: Player2",
                                     actions=[1, 2, 3, 4, 5, 6, 14]), CONTEXT)
    assert result.action_id == "1"


def test_chat_retry_uses_rejection_reason_and_broadcasts():
    seen_retries = []

    class RetryProvider(Provider):
        def complete_structured(self, messages, name, schema, *, timeout=None):
            if len(messages) > 2:
                seen_retries.append(messages[-1]["content"])
            return super().complete_structured(messages, name, schema, timeout=timeout)

    provider = RetryProvider(
        message("Who do you suspect?", recipient=2),
        message("Player2, who do you suspect?"),
    )
    logs = []
    bot = WerewolfV1(provider, review=False, log=logs.append)
    result = bot.choose_message(state(day=2, phase="messaging"), CONTEXT)

    assert result.content == "Player2, who do you suspect?"
    assert result.recipients == []
    assert "day=2 message v1_primary InvalidChoice" in logs[0]
    reason = "Private chat must go to a verified living teammate."
    assert reason in logs[0]
    assert reason in seen_retries[0]
    assert provider.calls[0][1]["private_recipient_options"] == []
    assert provider.calls[1][0] == "v1_retry"


@pytest.mark.parametrize("text", [
    "I am the seer. I checked Player4: wolf. Let's vote Player4.",
    "I investigated Player4 last night and they are a werewolf. Let's vote Player4.",
    "I'm the seer, and I checked Player4. Player4 is a werewolf. Let's vote Player4.",
])
def test_seer_can_recover_verified_disclosure_after_invalid_json(text):
    provider = Provider(ProviderError("the model's reply was not valid JSON"), message(text))
    bot = WerewolfV1(provider, review=False)
    result = bot.choose_message(state(phase="messaging", observation="Your role: seer\nPlayer4: wolf"), CONTEXT)

    assert result.recipients == []
    assert result.content == "I am the seer. I checked Player4: wolf. Let's vote Player4."


def test_plain_disclosure_cannot_reverse_verified_faction():
    provider = Provider(message("I checked Player4: villager."), message("Who is your top suspect?"))
    bot = WerewolfV1(provider, review=False)
    result = bot.choose_message(state(phase="messaging", observation="Your role: seer\nPlayer4: wolf"), CONTEXT)

    assert result.content == "Who is your top suspect?"


def test_seer_discussion_retry_sends_ordinary_text_without_a_decision_field():
    class SchemaCheckingProvider(Provider):
        def complete_structured(self, messages, name, schema, *, timeout=None):
            assert "decision" not in schema["properties"]
            assert json.loads(messages[1]["content"])["request_type"] == "message"
            return super().complete_structured(messages, name, schema, timeout=timeout)

    provider = SchemaCheckingProvider(
        message("I am the seer. I checked Player1: wolf."),
        message("Who is your top suspect?", decision="message"),
    )
    bot = WerewolfV1(provider, review=False)
    result = bot.choose_message(state(phase="messaging", observation="Your role: seer"), CONTEXT)
    assert result.content == "Who is your top suspect?"
    assert result.recipients == []
    assert [name for name, _, _ in provider.calls] == ["v1_primary", "v1_retry"]


def test_seer_can_disclose_a_verified_zero_seat_without_free_text():
    provider = Provider(message(reveal=0))
    context = DecisionContext("session-1", None, "werewolf", "agent-1", 1)
    bot = WerewolfV1(provider, review=False)
    result = bot.choose_message(
        state(phase="messaging", observation="Your role: seer\nPlayer0: wolf", seat=1),
        context,
    )
    assert result.content == "I am the seer. I checked Player0: wolf."
    assert result.recipients == []


@pytest.mark.parametrize("subphase,observation", [
    ("day_vote", "Your role: villager"),
    ("day_vote", "Your role: werewolf"),
    ("night_wolf", "Your role: werewolf"),
    ("night_seer", "Your role: seer"),
])
def test_integer_action_id_keeps_the_model_target_if_it_is_legal(subphase, observation):
    provider = Provider({"action_id": 4})
    bot = WerewolfV1(provider, review=False)
    result = bot.choose_action(state(subphase=subphase, observation=observation, actions=[2, 4]), CONTEXT)
    assert result.action_id == "4"
    assert len(provider.calls) == 1


def test_illegal_integer_and_boolean_action_ids_use_legal_fallback():
    provider = Provider({"action_id": 9}, {"action_id": True})
    bot = WerewolfV1(provider, review=False)
    assert bot.choose_action(state(actions=[1, 4]), CONTEXT).action_id == "1"
    assert [name for name, _, _ in provider.calls] == ["v1_primary", "v1_retry"]


def test_wolf_string_recipient_keeps_private_message_private():
    observation = "Your role: werewolf\nYour fellow wolves: Player2, Player6"
    provider = Provider(
        message("Can we coordinate on Player4?", recipient="6"),
        message("Can we coordinate on Player4?", recipient="2"),
    )
    bot = WerewolfV1(provider, review=False)
    result = bot.choose_message(state(phase="messaging", observation=observation, alive=range(6)), CONTEXT)
    assert result.recipients == [2]
    assert provider.calls[0][1]["private_recipient_options"] == [2]
    assert [name for name, _, _ in provider.calls] == ["v1_primary", "v1_retry"]


def test_villager_can_ask_about_past_ballots_after_a_malformed_response():
    question = "Player2, who voted for Player3?"
    provider = Provider({}, message(question))
    bot = WerewolfV1(provider, review=False)
    result = bot.choose_message(state(phase="messaging"), CONTEXT)
    assert result.content == question
    assert result.recipients == []
    assert [name for name, _, _ in provider.calls] == ["v1_primary", "v1_retry"]


@pytest.mark.parametrize("overflow", ["word " * 40, "longword " * 32])
def test_overlong_discussion_keeps_the_complete_opening_question(overflow):
    question = "Player2, who is your top suspect?"
    provider = Provider(message(f"{question} {overflow.strip()}."))
    bot = WerewolfV1(provider, review=False)

    result = bot.choose_message(state(phase="messaging"), CONTEXT)

    assert result.content == question
    assert len(provider.calls) == 1


def test_discussion_retries_when_the_first_sentence_cannot_fit():
    question = "Player2, who is your top suspect?"
    provider = Provider(message(f"{'word ' * 41}."), message(question))
    bot = WerewolfV1(provider, review=False)

    result = bot.choose_message(state(phase="messaging"), CONTEXT)

    assert result.content == question
    assert [name for name, _, _ in provider.calls] == ["v1_primary", "v1_retry"]


def test_ballot_question_does_not_exempt_following_unsupported_claim():
    provider = Provider(
        message("Who voted for Player3? Player2 voted for Player3."),
        message("Player2, who is your top suspect?"),
    )
    bot = WerewolfV1(provider, review=False)
    result = bot.choose_message(state(phase="messaging"), CONTEXT)
    assert result.content == "Player2, who is your top suspect?"
    assert [name for name, _, _ in provider.calls] == ["v1_primary", "v1_retry"]


WOLF = "Your role: WOLF\nYour fellow wolves: Player2"
SEER = "Your role: SEER\nPlayer4: villager"
RIVAL_SEERS = [
    chat(1, 3, "I am the seer. I checked Player4: werewolf."),
    chat(2, 5, "I am the real seer. I checked Player6: wolf."),
]


def test_the_model_is_shown_the_score_rows_behind_a_seat():
    provider = Provider(move(3))
    WerewolfV1(provider, review=False).choose_action(
        state(subphase="night_wolf", observation=WOLF, chat=RIVAL_SEERS, actions=[1, 3, 4, 5, 6]), CONTEXT)
    rows = provider.calls[0][1]["role_scores"]
    assert rows["3"]["claimed_seer"] and rows["3"]["public_statements"] == 1
    assert rows["2"]["band"] == "confirmed_wolf" and rows["2"]["verified"] == "wolf"
    assert rows["1"]["reasons"] == [] and rows["1"]["band"] == "uncertain"


def test_a_contested_night_kill_gets_a_blind_second_opinion():
    provider = Provider(move(4), move(5, review_issue="night_target",
                                      review_note="Player5's claim is the one the vote is forming around."))
    bot = WerewolfV1(provider)
    result = bot.choose_action(
        state(subphase="night_wolf", observation=WOLF, chat=RIVAL_SEERS, actions=[1, 3, 4, 5, 6]), CONTEXT)
    assert result.action_id == "5"
    name, payload, timeout = provider.calls[1]
    assert name == "v1_review" and 6 < timeout <= 7
    assert payload["review_focus"] == ["night_target"] and "role_scores" in payload


def test_a_rival_seer_claim_makes_the_night_check_worth_reviewing():
    provider = Provider(move(5), move(3, review_issue="investigation_value",
                                      review_note="Settling the rival seer decides which check to believe."))
    bot = WerewolfV1(provider)
    result = bot.choose_action(state(subphase="night_seer", observation=SEER, chat=RIVAL_SEERS), CONTEXT)
    assert result.action_id == "3"
    assert provider.calls[1][1]["review_focus"] == ["investigation_value"]


def test_an_uncontested_night_kill_is_not_reviewed():
    provider = Provider(move(4))
    WerewolfV1(provider).choose_action(state(subphase="night_wolf", observation=WOLF, actions=[1, 4, 6]), CONTEXT)
    assert [name for name, _, _ in provider.calls] == ["v1_primary"]


def test_a_night_review_leaves_the_same_days_vote_review_untouched():
    provider = Provider(
        move(4), move(5, review_issue="night_target", review_note="Two seer claims, one kill."),
        move(1), move(3, review_issue="parity", review_note="A village elimination reaches parity tonight."),
    )
    bot = WerewolfV1(provider)
    assert bot.choose_action(state(subphase="night_wolf", observation=WOLF, chat=RIVAL_SEERS,
                                   actions=[1, 3, 4, 5, 6]), CONTEXT).action_id == "5"
    assert bot.choose_action(state(subphase="day_vote", observation=WOLF, chat=RIVAL_SEERS,
                                   alive=range(5)), CONTEXT).action_id == "3"
    assert [name for name, _, _ in provider.calls] == ["v1_primary", "v1_review"] * 2


def test_night_fallback_targets_the_seat_threatening_the_pack_most():
    provider = Provider(ProviderError("down"), ProviderError("down"))
    bot = WerewolfV1(provider, review=False)
    result = bot.choose_action(state(subphase="night_wolf", observation=WOLF, chat=[
        chat(1, 5, "I am the seer. I checked Player4: werewolf. I will vote for Player4.")],
        actions=[1, 4, 5, 6]), CONTEXT)
    assert result.action_id == "5"


class AnySchemaProvider:
    """Answers whatever schema the agent asks for, so a match runs without a model.

    Reading the required fields rather than a scripted queue is the point: the
    agent can only finish a match if every schema it sends stays answerable.
    """

    model = "scripted"
    _fields = {"decision": "send",
               "message": "Player4 repeats one accusation with no new evidence. What is yours?",
               "reasoning_summary": "Scripted rationale.",
               "review_note": "Scripted note: the numbers favour the other seat.",
               "source_message": None, "vote_evidence": None, "reveal_check": None,
               "recipient": None, "evidence_updates": [], "role_hypotheses": []}

    def __init__(self):
        self.calls = []

    def complete_structured(self, messages, name, schema, *, timeout=None):
        payload = json.loads(messages[1]["content"])
        phase = payload.get("engine_phase") or payload.get("table_facts", {}).get("engine_phase")
        self.calls.append((name, payload.get("request_type"), phase, payload))
        answer = {}
        for key in schema["required"]:
            if key == "action_id":
                answer[key] = self._target(name, payload)
            elif key == "review_issue":
                answer[key] = (payload.get("review_focus") or [None])[0]
            else:
                answer[key] = self._fields[key]
        return answer

    @staticmethod
    def _target(name, payload):
        legal = [row["action_id"] for row in payload["legal_actions"]]
        rows = payload.get("role_scores") or {}
        order = sorted(legal, key=lambda seat: -(rows.get(seat, {}).get("suspicion") or 0))
        return order[1] if name == "v1_review" and len(order) > 1 else order[0]


def test_a_full_scripted_match_reaches_the_reviewer_and_shows_the_scores():
    provider = AnySchemaProvider()
    bot = WerewolfV1(provider)
    talk = [
        chat(1, 3, "I am the seer. I checked Player4: werewolf."),
        chat(2, 5, "I am the real seer. I checked Player6: wolf."),
        chat(3, 4, "I will vote for Player2."),
    ]
    votes = [{"day": 1, "votes": {"Player3": "Player4", "Player4": "Player3", "Player5": "Player6"}}]
    game = FakeMCPGameSession().queue_state(
        state(phase="messaging", subphase="day", observation=WOLF, chat=talk),
        state(subphase="day_vote", observation=WOLF, chat=talk),
        state(day=2, subphase="night_wolf", observation=WOLF, chat=talk, alive=range(6)),
        state(day=2, phase="messaging", subphase="day", observation=WOLF, chat=talk, alive=range(6), votes=votes),
        state(day=2, subphase="day_vote", observation=WOLF, chat=talk, alive=range(6), votes=votes),
        state(day=3, terminal=True, observation=WOLF, alive=range(5), votes=votes),
    ).queue_send_message({"phase": "moving"}, {"phase": "moving"}).queue_play_action({}, {}, {}).queue_result(
        {"your_return": 0.0, "termination_reason": "completed"}
    )
    final = run_game(game, CONTEXT, bot, sleep=lambda seconds: None)

    assert final.is_terminal
    reviews = {phase: call["review_focus"] for name, _, phase, call in provider.calls if name == "v1_review"}
    assert reviews == {"night_wolf": ["night_target"], "day_vote": ["parity", "vote_viability", "public_consistency"]}
    night = next(call for name, _, phase, call in provider.calls if phase == "night_wolf" and name == "v1_primary")
    assert sorted(night["role_scores"]) == sorted(row["action_id"] for row in night["legal_actions"])
    assert all(call["action_id"] for call in game.play_action_calls)
