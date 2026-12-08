"""The score layer: which evidence moves a seat, and how tuning changes the band."""

from examples.llm.werewolf import spoken_checks
from examples.llm.werewolf_memory import MatchMemory
from examples.llm.werewolf_scores import ScoreWeights, role_scores
from test_werewolf_v1 import chat, state


def scored(*, states, seat=0, weights=None):
    """Observe each state in order, then score from the last one's facts."""
    memory = MatchMemory()
    for row in states:
        facts = memory.observe(state(**row), seat)
    return role_scores(memory, facts, seat, weights)


def factors(rows, seat):
    return {reason["factor"] for reason in rows[seat]["reasons"]}


def test_own_seat_is_never_scored():
    assert 0 not in scored(states=[{"observation": "Your role: seer\nPlayer4: wolf"}])


def test_a_check_only_sets_the_band_and_verified_flag():
    rows = scored(states=[{"observation": "Your role: seer\nPlayer4: wolf\nPlayer5: villager"}])
    assert rows[4]["band"] == "confirmed_wolf" and rows[4]["verified"] == "wolf"
    assert rows[5]["band"] == "confirmed_village" and rows[5]["suspicion"] < rows[4]["suspicion"]


def test_a_rival_claim_contradicted_by_a_real_check_is_the_heaviest_factor():
    rows = scored(states=[{
        "observation": "Your role: seer\nPlayer4: villager",
        "chat": [chat(1, 3, "I am the seer. I checked Player4: werewolf.")],
    }])
    assert "false_check_claim" in factors(rows, 3) and rows[3]["reasons"][0]["factor"] == "false_check_claim"
    assert rows[3]["band"] == "likely_wolf" and rows[3]["claimed_seer"] is True


def test_a_claim_matching_a_real_check_lowers_suspicion():
    clean = scored(states=[{"observation": "Your role: seer\nPlayer4: villager"}])
    agree = scored(states=[{
        "observation": "Your role: seer\nPlayer4: villager",
        "chat": [chat(1, 3, "I am the seer. I checked Player4: villager.")],
    }])
    assert agree[3]["suspicion"] < clean[3]["suspicion"]
    assert "corroborated_check" in factors(agree, 3)


def test_a_wolf_claim_requires_verified_wolf_identity_to_be_corroborated():
    claim = {"chat": [chat(1, 3, "I checked Player4: wolf.")]}
    unknown = scored(states=[claim])
    verified = scored(states=[{**claim, "observation": "Your role: seer\nPlayer4: wolf"}])
    assert unknown[3]["suspicion"] == 0
    assert "corroborated_check" not in factors(unknown, 3)
    assert "corroborated_check" in factors(verified, 3)


def test_a_said_vote_the_ballot_broke_is_recorded_with_the_day():
    rows = scored(states=[
        {"day": 1, "chat": [chat(1, 3, "I will vote for Player4.")]},
        {"day": 2, "chat": [chat(1, 3, "I will vote for Player4.")], "votes": [
            {"day": 1, "votes": {"Player3": "Player5", "Player4": "Player5", "Player6": "Player5"}}]},
    ])
    reason = next(row for row in rows[3]["reasons"] if row["factor"] == "broken_vote_promise")
    assert reason["detail"] == "Day 1: promised Player4, voted Player5" and reason["message_id"] == 1


def test_a_broken_vote_promise_survives_the_promised_targets_elimination():
    rows = scored(states=[
        {"day": 1, "chat": [chat(1, 3, "I will vote for Player4.")]},
        {"day": 2, "alive": [0, 1, 2, 3, 5, 6], "votes": [
            {"day": 1, "votes": {"Player1": "Player4", "Player2": "Player4", "Player3": "Player5"}}]},
    ])
    assert "broken_vote_promise" in factors(rows, 3)
    assert rows[3]["current_support"] == 0


def test_a_promise_that_landed_on_a_cleared_seat_is_charged_twice_for_two_reasons():
    rows = scored(states=[
        {"day": 1, "observation": "Your role: seer\nPlayer4: villager", "chat": [chat(1, 3, "I will vote for Player5.")]},
        {"day": 2, "observation": "Your role: seer\nPlayer4: villager",
         "chat": [chat(1, 3, "I will vote for Player5.")], "votes": [
            {"day": 1, "votes": {"Player3": "Player4", "Player5": "Player4", "Player6": "Player4"}}]},
    ])
    assert {"broken_vote_promise", "attacked_a_verified_village"} <= factors(rows, 3)


def test_a_seat_the_wolves_all_backed_is_only_visible_to_a_wolf():
    first = {"day": 1, "chat": [chat(1, 2, "Let us talk."), chat(2, 3, "Let us talk.")], "actions": [1, 4, 5, 6]}
    second = {"day": 2, "chat": [chat(1, 2, "Let us talk."), chat(2, 3, "Let us talk.")], "actions": [1, 4, 5, 6],
              "votes": [{"day": 1, "votes": {"Player2": "Player6", "Player3": "Player6", "Player4": "Player6"}}]}
    as_wolf = scored(states=[dict(first, observation="Your role: WOLF\nYour fellow wolves: Player2"),
                             dict(second, observation="Your role: WOLF\nYour fellow wolves: Player2")])
    as_village = scored(states=[dict(first, observation="Your role: villager"),
                                dict(second, observation="Your role: villager")])
    assert "votes_with_pack" in factors(as_wolf, 4)
    assert "votes_with_pack" not in factors(as_village, 4)


def test_pressure_on_the_pack_and_current_support_are_reported_per_seat():
    rows = scored(states=[{
        "day": 2, "observation": "Your role: seer\nPlayer5: wolf", "chat": [
            chat(1, 3, "I am the seer. I checked Player5: werewolf. I will vote for Player5."),
            chat(2, 4, "I will vote for Player5 too."),
        ]}])
    assert rows[3]["pressure_on_pack"] == 1 and rows[5]["current_support"] == 2
    assert rows[5]["band"] == "confirmed_wolf" and rows[3]["band"] == "likely_village"


def test_lone_accuser_and_silence_are_small_penalties():
    rows = scored(states=[{"day": 3, "chat": [chat(1, 3, "I will vote for Player4.")], "actions": [1, 2, 3, 4]}])
    assert "lone_accuser" in factors(rows, 3) and "spoke_nothing" in factors(rows, 1)
    assert rows[3]["suspicion"] == 0.4 and rows[1]["suspicion"] == 0.25


def test_every_reason_names_a_weight_on_the_dataclass():
    weights = vars(ScoreWeights())
    rows = scored(states=[{
        "observation": "Your role: seer\nPlayer4: villager",
        "chat": [chat(1, 3, "I am the seer. I checked Player4: werewolf. Player5 is up to no good.")],
    }])
    assert factors(rows, 3) <= set(weights)


def test_weights_are_tunable_and_only_the_named_factor_moves():
    rows = scored(states=[{"day": 1, "chat": [chat(1, 3, "I will vote for Player4.")], "actions": [1, 2, 3, 4]}],
                  weights=ScoreWeights.from_env({"WEREWOLF_SCORE_LONE_ACCUSER": "0.0"}))
    assert "lone_accuser" not in factors(rows, 3) and rows[3]["suspicion"] == 0.0


def test_a_bad_override_is_ignored_rather_than_crashing_the_seat():
    assert ScoreWeights.from_env({"WEREWOLF_SCORE_LONE_ACCUSER": "often", "WEREWOLF_SCORE_SPOKE_NOTHING": ""}) \
        == ScoreWeights()


def test_a_claimed_result_binds_to_the_seat_named_in_its_own_clause():
    assert spoken_checks("I am the seer. I checked Player4, they are a werewolf.") == [(4, "wolf")]
    assert spoken_checks("I checked Player4: villager.") == [(4, "village")]
    assert spoken_checks("Player9 is the seer, not me.") == []
    assert spoken_checks("Player4 is not the wolf; Player6 is the werewolf.") == [(6, "wolf")]


def test_an_exonerating_sentence_does_not_become_a_contradicted_claim():
    rows = scored(states=[{
        "observation": "Your role: seer\nPlayer4: villager",
        "chat": [chat(1, 3, "I am the seer. Player4 is not the wolf; Player6 is the real threat.")],
    }])
    assert "false_check_claim" not in factors(rows, 3) and rows[3]["claimed_seer"] is True
