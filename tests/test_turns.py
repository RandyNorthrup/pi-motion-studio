"""Whose turn it is with the remote: nobody disturbs a running game, and nobody blocks it for the others."""

import pytest

from motion_studio.turns import ANIMALS, CALL, FREE, NEXT, PICTURE, Turns, animal

ANNA, BEN, CLEO = "192.168.4.20", "192.168.4.21", "192.168.4.22"
LIMIT = 300


class Evening:
    """Runs the turns second by second, as the display loop does."""

    def __init__(self):
        self.turns, self.now = Turns(), 1000.0
        self.open = {ANNA, BEN, CLEO}   # phones that show the page. All others are in a pocket, or gone
        self.there = {ANNA, BEN, CLEO}  # people who answer when the picture calls them

    def wait(self, seconds, *, seen=False, pause=True, patience=(120, 60)):
        """Everything that happened, as (after how many seconds, what)."""
        news = []
        for passed in range(1, round(seconds) + 1):
            self.now += 1
            for phone in self.open:
                self.turns.hear(phone, self.now)
            called = self.turns.called(self.now)
            if called and not called[1] and self.turns.line[0] in self.there:
                self.turns.answer(self.now)
            what = self.turns.update(self.now, seen=seen, pause=pause, limit=LIMIT, patience=patience)
            if what:
                news.append((passed, what))
        return news

    def take(self, phone, **options):
        return self.turns.take(phone, self.now, **options)

    def report(self, phone):
        return self.turns.report(phone, LIMIT, self.now)


@pytest.fixture()
def evening():
    return Evening()


def test_only_the_phone_that_started_the_game_can_change_it(evening):
    assert evening.report(ANNA)["free"]
    assert evening.take(ANNA)
    assert not evening.take(BEN) and evening.take(ANNA)
    assert evening.report(ANNA)["yours"]
    seen_by_ben = evening.report(BEN)
    assert not seen_by_ben["yours"] and not seen_by_ben["free"] and seen_by_ben["by"] == "phone" and seen_by_ben["place"] is None


def test_a_long_game_goes_on_while_nobody_else_waits(evening):
    evening.take(ANNA)
    assert evening.wait(3600, seen=True, pause=False) == [] and evening.report(ANNA)["yours"]


def test_who_walks_away_hands_the_remote_back(evening):
    evening.take(ANNA)
    evening.open.discard(ANNA)
    assert evening.wait(70) == [(61, FREE)]
    assert evening.take(BEN)


def test_who_stays_connected_but_stops_playing_hands_it_back_a_little_later(evening):
    evening.take(ANNA)
    assert evening.wait(130) == [(121, FREE)]


def test_a_locked_phone_does_not_end_the_game_of_people_who_still_play(evening):
    evening.take(ANNA)
    evening.open.discard(ANNA)
    assert evening.wait(600, seen=True) == []
    evening.turns.ask(BEN, evening.now)
    assert evening.wait(100, seen=True, pause=False) == [], "not in the middle of a round"
    assert evening.wait(3, seen=True) == [(1, NEXT)]


def test_however_long_a_turn_has_lasted_its_end_is_announced(evening):
    evening.take(ANNA)
    evening.wait(1000, seen=True)
    assert evening.turns.ending(evening.now, LIMIT) is None
    evening.turns.ask(BEN, evening.now)
    assert evening.wait(10, seen=True) == [] and 5 < evening.turns.ending(evening.now, LIMIT) < 15
    assert evening.wait(20, seen=True) == [(12, NEXT)]


def test_an_idle_player_is_asked_first_and_the_answer_counts(evening):
    evening.take(ANNA)
    evening.turns.ask(BEN, evening.now)
    assert evening.wait(14) == [] and evening.report(ANNA)["asked"] == 0
    assert evening.wait(6) == [] and 0 < evening.report(ANNA)["asked"] <= 10 and evening.report(BEN)["asked"] == 0
    evening.turns.stay(BEN, evening.now)
    assert evening.report(ANNA)["asked"] > 0, "only the holder can answer"
    evening.turns.stay(ANNA, evening.now)
    assert evening.report(ANNA)["asked"] == 0
    assert evening.wait(40) == [(31, NEXT)] and evening.report(BEN)["yours"]


def test_a_turn_ends_after_its_time_but_never_during_a_round(evening):
    evening.take(ANNA)
    evening.turns.ask(BEN, evening.now)
    assert evening.report(BEN) | {"wait": 300, "place": 0} == evening.report(BEN)
    assert evening.wait(LIMIT + 60, seen=True, pause=False) == []
    assert evening.wait(1, seen=True, pause=True) == [(1, NEXT)]


def test_nobody_can_hold_the_remote_with_a_round_that_never_ends(evening):
    evening.take(ANNA)
    evening.turns.ask(BEN, evening.now)
    news = evening.wait(LIMIT + 200, seen=True, pause=False)
    assert news[0] == (LIMIT + 121, NEXT)


def test_pressing_buttons_all_the_time_does_not_prolong_a_turn(evening):
    evening.take(ANNA)
    evening.turns.ask(BEN, evening.now)
    for _ in range(LIMIT):
        assert evening.take(ANNA) and evening.wait(1) == []
    assert evening.wait(1) == [(1, NEXT)] and not evening.take(ANNA)


def test_the_line_is_fair_and_every_phone_has_one_place(evening):
    evening.take(ANNA)
    for phone in (BEN, CLEO, BEN, BEN, ANNA):
        evening.turns.ask(phone, evening.now)
    assert evening.turns.line == [BEN, CLEO]
    assert evening.report(CLEO)["place"] == 1 and evening.report(CLEO)["wait"] == 2 * LIMIT
    evening.turns.leave(BEN)
    assert evening.report(CLEO)["place"] == 0


def test_who_does_not_use_a_turn_passes_it_on(evening):
    evening.take(ANNA)
    evening.turns.ask(BEN, evening.now)
    evening.turns.ask(CLEO, evening.now)
    evening.turns.stop()
    assert evening.wait(1) == [(1, NEXT)] and evening.turns.invited == evening.report(BEN)["animal"] and evening.report(BEN)["start"] > 20
    assert evening.wait(30) == [(26, NEXT)] and evening.report(CLEO)["yours"]
    assert evening.take(CLEO) and evening.turns.invited is None


def test_nobody_has_to_keep_a_phone_open_while_waiting(evening):
    evening.take(ANNA)
    for phone in (BEN, CLEO):
        evening.turns.ask(phone, evening.now)
    evening.open = {ANNA}
    news = evening.wait(LIMIT + 5, seen=True)
    assert news == [(LIMIT + 1, NEXT)] and evening.report(BEN)["yours"], "the picture called Ben, who answered there"
    evening.turns.chosen(evening.now)
    assert evening.report(BEN)["yours"], "a choice on the picture uses this turn"
    assert evening.wait(LIMIT + 1, seen=True) == [(LIMIT - 3, NEXT)] and evening.report(CLEO)["yours"]


def test_a_game_never_ends_for_people_who_have_left(evening):
    evening.take(ANNA)
    for phone in (BEN, CLEO):
        evening.turns.ask(phone, evening.now)
    evening.there.clear()
    assert evening.wait(LIMIT + 200, seen=True) == [] and evening.report(ANNA)["yours"]
    assert evening.turns.line == [] and evening.turns.called(evening.now) is None


def test_who_is_there_does_not_wait_for_those_who_have_left(evening):
    evening.take(ANNA)
    gone = [f"192.168.4.{n}" for n in (90, 91)]
    for phone in (*gone, CLEO):
        evening.turns.ask(phone, evening.now)
    assert evening.report(CLEO)["place"] == 2
    evening.wait(LIMIT - 74, seen=True)
    assert evening.report(gone[0])["called"] and not evening.report(CLEO)["called"]
    news = evening.wait(80, seen=True)
    assert news == [(75, NEXT)] and evening.report(CLEO)["yours"], "the others were called in time, and no second is lost for them"


def test_a_call_ends_with_an_answer_or_with_the_next_name(evening):
    evening.take(ANNA)
    evening.wait(LIMIT, seen=True)
    for phone in (BEN, CLEO):
        evening.turns.ask(phone, evening.now - 200)
    evening.there.clear()
    evening.wait(1, seen=True, pause=False)
    ben, cleo = evening.report(BEN)["animal"], evening.report(CLEO)["animal"]
    assert ben != cleo and evening.turns.called(evening.now) == (ben, False)
    evening.wait(CALL, seen=True, pause=False)
    assert evening.turns.called(evening.now)[0] == ben
    evening.wait(2, seen=True, pause=False)
    assert evening.turns.called(evening.now) == (cleo, False) and evening.report(BEN)["place"] is None
    evening.turns.stay(CLEO, evening.now)
    assert evening.turns.called(evening.now) == (cleo, True)
    assert evening.wait(100, seen=True, pause=False) == [], "Cleo has answered, but the round comes first"
    assert evening.wait(1, seen=True) == [(1, NEXT)]


def test_who_got_in_line_a_moment_ago_is_not_called_in_vain(evening):
    evening.take(ANNA)
    evening.wait(LIMIT - 120, seen=True, pause=False)
    evening.turns.ask(BEN, evening.now)
    evening.there.clear()
    evening.wait(50, seen=True, pause=False)
    assert evening.turns.called(evening.now)[1], "the tap was 50 seconds ago"
    evening.wait(100, seen=True, pause=False)
    assert evening.turns.called(evening.now)[1] and evening.report(BEN)["place"] == 0, "that answer does not expire"


def test_every_phone_in_the_line_is_another_animal(evening):
    evening.take(ANNA)
    phones = [f"192.168.4.{n}" for n in range(30, 60)]
    for phone in phones:
        evening.turns.ask(phone, evening.now)
    names = [animal(evening.report(phone)["animal"]) for phone in phones]
    assert len(set(names)) == len(phones) and names[:len(ANIMALS)] == list(ANIMALS) and names[len(ANIMALS)] == "Panda 2"
    # A name is free again when its owner has left, but nobody loses a name while waiting.
    evening.turns.leave(phones[0])
    for n in range(60, 80):
        evening.turns.ask(f"192.168.4.{n}", evening.now)
    evening.turns.ask(phones[0], evening.now)
    line = [evening.report(phone)["animal"] for phone in evening.turns.line]
    assert len(set(line)) == len(line) == 50


def test_players_in_the_picture_do_not_use_up_the_turn_of_a_phone_that_lies_around(evening):
    evening.take(ANNA)
    evening.turns.ask(BEN, evening.now - 200)
    evening.turns.stop()
    evening.wait(1)
    assert evening.turns.invited is not None
    evening.turns.chosen(evening.now)
    assert evening.report(BEN)["by"] == "picture"
    evening.turns.ask(CLEO, evening.now)
    assert evening.wait(70, seen=True) == [(61, NEXT)], "so the next one waits for a short turn, not for a long one"


def test_choosing_may_take_a_while_but_not_for_ever(evening):
    evening.turns.ask(ANNA, evening.now)
    for _ in range(5):
        assert evening.wait(10) == []
        evening.turns.stay(ANNA, evening.now)
    assert evening.wait(12) == [(11, FREE)]


def test_people_who_play_without_a_phone_are_safe_until_the_end_of_their_round(evening):
    evening.turns.playing(evening.now)
    assert evening.turns.holder == PICTURE and not evening.take(BEN)
    evening.turns.ask(BEN, evening.now)
    assert evening.wait(75, seen=True, pause=False) == []
    assert evening.wait(1, seen=True, pause=True) == [(1, NEXT)]


def test_a_choice_on_the_picture_does_not_take_the_turn_from_a_phone(evening):
    evening.take(ANNA)
    evening.turns.chosen(evening.now)
    evening.turns.left()
    assert evening.report(ANNA)["yours"]
    evening.turns.stop()
    evening.wait(1)
    evening.turns.chosen(evening.now)
    assert evening.report(BEN)["by"] == "picture"
    evening.turns.left()
    assert evening.report(BEN)["free"]


def test_the_host_can_always_step_in_and_that_choice_stays(evening):
    evening.take(ANNA)
    assert evening.take(CLEO, host=True) and not evening.take(ANNA)
    assert evening.report(ANNA)["by"] == "host"
    assert evening.wait(400) == [], "the picture of a host needs no players"
    assert evening.report(ANNA)["free"]


def test_without_the_rule_every_phone_may_change_everything(evening):
    assert evening.take(ANNA, shared=True) and evening.take(BEN, shared=True) and evening.take(ANNA, shared=True)
