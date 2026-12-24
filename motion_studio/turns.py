"""Whose turn it is. One phone at a time holds the remote, so that nobody can disturb a running game.

A phone is known by its address on the Wi-Fi. Its cookie would not do: the window that opens after joining
and the browser of the same phone have separate ones, and a new cookie would be a new place in the line.

Nobody has to look at a phone while waiting. Everybody in the line is an animal, and the picture calls it before
its turn comes. Who does not answer, on the phone or on the picture, has left: the next one is called, and the
running game goes on in the meantime.
"""

import threading
import time

PICTURE = "picture"     # the holder while people play without a phone
FREE, NEXT = "free", "next"

# In the order of the "animals" sheet.
ANIMALS = ("Panda", "Kangaroo", "Lion", "Elephant", "Polar Bear", "Llama", "Camel", "Toucan", "Eagle", "Tiger", "Fox", "Whale")

HERE = 10.0             # seconds since the last word from a phone during which its page counts as open
CALL = 30.0             # seconds the next one has to answer
AHEAD = 75.0            # so long before a turn ends the calls begin. That is time enough to find somebody who is there
TAPPED = 90.0           # seconds during which a tap on the phone answers a call beforehand
QUIET, ANSWER = 15.0, 15.0  # while others wait: seconds without a sign of the holder until it is asked, and to answer
START, BROWSE = 25.0, 60.0  # seconds without a tap until an unused turn ends, and its longest time
NOTICE = 20.0           # the least time between the wish of the next one and the end of a turn, however long it has lasted
OVERTIME = 120.0        # a turn ends so long after its time, even if its round never does
WITHOUT_PHONE = 60.0    # the longest turn of people who play without a phone: the picture itself always obeys them
NEVER = float("-inf")


def animal(number):
    """What the animal with this number is called. There are more phones than kinds of animals."""
    kind = ANIMALS[number % len(ANIMALS)]
    return kind if number < len(ANIMALS) else f"{kind} {number // len(ANIMALS) + 1}"


class Turns:
    def __init__(self):
        self.lock = threading.Lock()
        self.holder, self.host = None, False
        self.line = []
        self._heard, self._tapped = {}, {}
        self._called, self._called_at = None, 0.0  # the next phone, once it has to say that somebody is there
        self._numbers, self._next_animal = {}, 0  # which animal a phone is
        self._since = self._sign = 0.0  # when the turn began, and the last sign that it is still wanted
        self._wanted = None             # since when somebody waits for this turn to end
        self._used = self._ended = False
        self._there = True              # whether somebody has shown up for this turn

    # -- phones ---------------------------------------------------------------------
    def hear(self, phone, now=None):
        """The page is open on this phone."""
        with self.lock:
            self._heard[phone] = time.monotonic() if now is None else now

    def take(self, phone, now=None, *, host=False, shared=False):
        """A phone wants to change something. Returns whether it may."""
        now = time.monotonic() if now is None else now
        with self.lock:
            if self.holder is not None and self.holder != phone and not (host or shared):
                return False
            if self.holder != phone or host != self.host:
                self._give(phone, now, host=host)
            self._sign, self._used = now, True
            return True

    def ask(self, phone, now=None):
        """Get in line. If the remote is free, the turn begins right away."""
        now = time.monotonic() if now is None else now
        with self.lock:
            self._tapped[phone] = now
            if phone not in self.line:
                self._name(phone)
            if self.holder is None:
                self._give(phone, now)
            elif phone != self.holder and phone not in self.line:
                self.line.append(phone)

    def leave(self, phone):
        """Get out of the line."""
        with self.lock:
            if phone in self.line:
                self.line.remove(phone)

    def stay(self, phone, now=None):
        """The answer to "Are you still playing?", or in the line to "Are you still here?"."""
        now = time.monotonic() if now is None else now
        with self.lock:
            self._tapped[phone] = now
            if phone == self.holder:
                self._sign = now

    def stop(self):
        """The end of a turn before its time."""
        with self.lock:
            if self.holder is not None:
                self.holder, self._ended = None, True

    # -- people in front of the picture --------------------------------------------------
    def chosen(self, now):
        """Somebody chose a game on the picture itself. That uses the turn of a phone, unless its owner has not shown up."""
        with self.lock:
            if self.holder is None or not self._used and not self._there:
                self._give(PICTURE, now)
            self._sign, self._used = now, True

    def playing(self, now):
        """A round is running. If nobody holds the remote, it is safe from phones until its end."""
        with self.lock:
            if self.holder is None:
                self._give(PICTURE, now)
                self._used = True

    def left(self):
        """People went back to the menu on the picture."""
        with self.lock:
            if self.holder == PICTURE:
                self.holder = None

    # -- the display loop ----------------------------------------------------------------
    def update(self, now, *, seen, pause, limit, patience):
        """Move on when it is time. Returns FREE when a turn has ended, NEXT when another one has begun, or "".
        What the host has chosen stays on without a sign of life, so the end of such a turn is no news.

        ``seen``: people play in the picture. ``pause``: no round would be interrupted now. ``limit``: seconds a turn
        lasts while others wait. ``patience``: seconds without a sign until the remote is free again, if the page
        of the holder is still open, and if it is not.
        """
        with self.lock:
            if seen:
                self._sign = now
            ended, self._ended = self._ended, False
            following = self.line[0] if self.line else None
            if following is None:
                self._wanted = None
            elif self._wanted is None:
                self._wanted = now
            if self.holder is not None:
                quiet, late = now - self._sign, now - self._end_of_turn(limit, now)
                if following is not None and self._used and (late > -AHEAD or quiet > QUIET):
                    following = self._call(following, now)
                if not self._used:
                    due = quiet > START or now - self._since > BROWSE
                elif following is None:
                    due = quiet > patience[0 if self._here(self.holder, now) else 1]
                else:
                    due = self._ready(following, now) and (quiet > QUIET + ANSWER or late > OVERTIME or late > 0 and pause)
                if not due:
                    return ""
                self.holder, ended = None, not self.host
            if following is not None:
                there = self._ready(following, now)
                self._give(following, now)
                self._there = there
                self.line.remove(following)
                return NEXT
            return FREE if ended else ""

    def ending(self, now, limit):
        """Seconds until the turn passes on, None unless somebody is there to take it."""
        with self.lock:
            if self.holder is None or not self.line or not self._ready(self.line[0], now):
                return None
            return max(0.0, self._end_of_turn(limit, now) - now)

    def called(self, now):
        """(animal, whether it has answered) of the next one, while the picture should call it."""
        with self.lock:
            if self._called is None or self._called not in self.line:
                return None
            return self._name(self._called), self._ready(self._called, now)

    def answer(self, now):
        """Somebody answered the call on the picture."""
        with self.lock:
            if self._called is not None:
                self._tapped[self._called] = now

    @property
    def invited(self):
        """The animal that has its turn but has not chosen anything yet, or None."""
        with self.lock:
            return None if self.holder in (None, PICTURE) or self._used else self._name(self.holder)

    def report(self, phone, limit, now=None):
        """What the page on this phone has to know."""
        now = time.monotonic() if now is None else now
        with self.lock:
            yours, quiet = self.holder == phone, now - self._sign
            place = self.line.index(phone) if phone in self.line else None
            called = place == 0 and phone == self._called and not self._ready(phone, now)
            asked = yours and self._used and quiet > QUIET and self.line
            return {
                "yours": yours, "free": self.holder is None, "waiting": len(self.line), "place": place, "animal": self._numbers.get(phone),
                "by": "" if self.holder is None else "host" if self.host else "picture" if self.holder == PICTURE else "phone",
                "wait": None if place is None else round(max(0.0, self._end_of_turn(limit, now) - now) + place * limit),
                "asked": max(1, round(QUIET + ANSWER - quiet)) if asked else 0,
                "called": max(1, round(CALL - (now - self._called_at))) if called else 0,
                "start": max(1, round(START - quiet)) if yours and not self._used else 0,
            }

    # -- helpers, with the lock held --------------------------------------------------------
    def _give(self, phone, now, *, host=False):
        self.holder, self.host = phone, host
        self._since = self._sign = now
        self._wanted = self._called = None
        self._used, self._ended, self._there = False, False, True
        if phone in self.line and host:
            self.line.remove(phone)

    def _end_of_turn(self, limit, now):
        fair = self._since + (min(limit, WITHOUT_PHONE) if self.holder == PICTURE else limit)
        return max(fair, (now if self._wanted is None else self._wanted) + NOTICE)

    def _here(self, phone, now):
        return now - self._heard.get(phone, NEVER) < HERE

    def _ready(self, phone, now):
        """Whether its owner is there: a call has been answered, or the phone was in use a moment ago."""
        tapped = self._tapped.get(phone, NEVER)
        return now - tapped < TAPPED or phone == self._called and tapped >= self._called_at

    def _call(self, phone, now):
        """Make sure that somebody is there before a game ends for them. Without an answer the next one is called."""
        if self._called != phone:
            if self._ready(phone, now):
                self._tapped[phone] = now  # no need to ask, and it stays answered
            self._called, self._called_at = phone, now
        elif now - self._called_at > CALL and not self._ready(phone, now):
            self.line.remove(phone)
            return self._call(self.line[0], now) if self.line else None
        return phone

    def _name(self, phone):
        """The number of its animal. Two phones in the line never share one."""
        taken = {self._numbers.get(other) for other in (*self.line, self.holder) if other != phone}
        if self._numbers.get(phone) in {None, *taken}:
            number = self._next_animal
            while number in taken:
                number += 1
            self._numbers[phone], self._next_animal = number, (number + 1) % len(ANIMALS)
        return self._numbers[phone]
