"""Names of visuals as they can be shown to guests. People all over the world have made up these names, and some hold words that nobody wants on a wall.

The names in the collection stay as they are, so that a search still finds them.
"""

import re

# These also count as a part of a longer word,
PARTS = ("arsehole", "asshole", "bastard", "bitch", "blowjob", "bunghole", "butthole", "cunt", "dildo", "faggot", "fuck", "hentai", "jizz", "masturb", "nigga", "nigger", "orgasm", "pussies", "pussy", "shit", "wank", "whore")
# and these only as a word of their own, because others have them inside: a peacock, an analyzer, grapes.
WORDS = ("anal", "anus", "arse", "boob", "clit", "clitoris", "cock", "coon", "cum", "cumming", "dick", "dickhead", "dyke", "fag", "gook", "hitler", "incest", "molester", "nazi", "negro", "paki", "pedo", "penis", "piss", "pissed",
         "pissing", "porn", "porno", "rape", "raped", "rapist", "rectum", "retard", "retarded", "semen", "slut", "spic", "testicle", "tit", "titties", "tranny", "twat", "vagina", "vaginal")
HIDDEN = "***"
_LIKELY = re.compile("|".join(PARTS + WORDS), re.IGNORECASE)        # this is much quicker, and most names have none of them
_RUDE = re.compile(rf"[^\W_]*(?:{'|'.join(PARTS)})[^\W_]*|(?<![^\W_])(?:{'|'.join(WORDS)})s?(?![^\W_])", re.IGNORECASE)


def polite(name):
    """The name, with stars in the place of rude words."""
    return _RUDE.sub(HIDDEN, name) if _LIKELY.search(name) else name
