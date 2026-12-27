"""Brings the music of a phone to a speaker, always equally late, so that the picture can be just as late.

The clock of a phone and the one of a speaker never run equally fast. If nobody took care of
that, the music would fall behind the picture more and more, or it would have gaps. So this
keeps a little of it in stock, and makes it longer or shorter by less than anybody can hear
when the stock gets too small or too large. The speaker sets the pace.

It is a program of its own, so that the music never waits for the picture. ears.py starts it:

    recorder | python relay.py 5 | player

It reads the music, writes it to the player, and gives the studio a copy through the open file
with this number, at the moment when it goes to the player. ``clicks`` behind the number means
one click each second instead of music, to see and hear whether both come at the same time.
"""

from array import array
import os
import select
import sys

RATE, FRAME = 44100, 4                      # sounds in a second, and bytes of each: two sides with 16 bits
PIECE = RATE // 100 * FRAME                 # bytes that are handed on at once: a hundredth of a second
SILENCE = bytes(PIECE)
STOCK = 12 * PIECE                          # what there should be. Bluetooth is late by up to a tenth of a second now and then
NEAR, FAR = PIECE, 25 * PIECE               # how far from that it may be, and from when on it is not worth to be gentle
SLOWNESS = 0.005                            # how much each piece counts for the usual stock. That makes it an average of two seconds
CLICK = 100                                 # pieces from one click to the next


def stretched(piece, frames):
    """The same sound with a different number of frames."""
    old, new = array("h", bytes(piece)), array("h", bytes(frames * FRAME))
    last, scale = len(old) // 2 - 1, (len(old) // 2 - 1) / (frames - 1)
    for frame in range(frames):
        place = frame * scale
        at = min(int(place), last - 1)
        part = place - at
        for side in 0, 1:
            here = old[at * 2 + side]
            new[frame * 2 + side] = round(here + (old[at * 2 + 2 + side] - here) * part)
    return new.tobytes()


class Relay:
    """``take`` gets what the phone sends, and ``give`` has the next piece for the speaker."""

    def __init__(self):
        self.waiting, self.flowing, self.usual = bytearray(), False, STOCK

    def take(self, data):
        self.waiting += data
        if len(self.waiting) > STOCK + FAR:         # after a disturbance everything comes at once
            del self.waiting[:(len(self.waiting) - STOCK) // FRAME * FRAME]
            self.usual = STOCK

    def give(self):
        if not self.flowing:
            if len(self.waiting) < STOCK:
                return SILENCE
            self.flowing, self.usual = True, STOCK
        if len(self.waiting) < PIECE + FRAME:       # the music is over, or the phone is out of reach
            self.flowing = False
            rest = bytes(self.waiting[:len(self.waiting) // FRAME * FRAME])
            self.waiting.clear()
            return (rest + SILENCE)[:PIECE]
        self.usual += (len(self.waiting) - self.usual) * SLOWNESS
        size = PIECE + (FRAME if self.usual > STOCK + NEAR else -FRAME if self.usual < STOCK - NEAR else 0)
        piece = bytes(self.waiting[:size])
        del self.waiting[:size]
        return piece if size == PIECE else stretched(piece, PIECE // FRAME)


class Clicks:
    """A click each second."""

    flowing = True

    def __init__(self):
        self._next = 0
        sound = array("h", bytes(PIECE))
        for frame in range(PIECE // FRAME):
            loud = int(20000 * (1 - frame / (PIECE // FRAME)) ** 2)
            sound[frame * 2] = sound[frame * 2 + 1] = loud if frame // 11 % 2 else -loud       # a tone of 2000 Hz that fades away
        self._click = sound.tobytes()

    def take(self, _data):
        pass

    def give(self):
        self._next = (self._next + 1) % CLICK
        return SILENCE if self._next else self._click


def run(copy, source, *, come=0, go=1):
    """Until one of the others has ended."""
    for number in come, go, copy:
        os.set_blocking(number, False)
    poll, rest, over = select.poll(), b"", False
    poll.register(come, select.POLLIN)
    poll.register(go, select.POLLOUT)
    while True:
        for number, what in poll.poll():
            if number == come:
                data = os.read(come, 1 << 16)
                if data:
                    source.take(data)
                else:
                    over = True         # what is in stock still has to come out
                    poll.unregister(come)
            elif what & (select.POLLERR | select.POLLHUP):
                return
            else:
                if not rest:
                    if over and not source.flowing:
                        return
                    rest = source.give()
                    try:
                        os.write(copy, rest)
                    except BlockingIOError:
                        pass            # the picture has been busy for long, and does not need the old sound any more
                rest = rest[os.write(go, rest):]


if __name__ == "__main__":
    try:
        run(int(sys.argv[1]), Clicks() if "clicks" in sys.argv else Relay())
    except BrokenPipeError:
        pass
