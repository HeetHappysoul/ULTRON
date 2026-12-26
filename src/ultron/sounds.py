"""Compare names by how they sound, with the sound changes common in Indian English.

Speech models trained mostly on American voices often write "bain" when an Indian
speaker says "Paint": the P has no puff of air, so it is taken for a B, and the last T
is soft enough to go missing. Spelling comparison cannot see that. This can.
"""

import re

SOUND_SCORE = 0.8
_FIRST_SOUND = 0.4  # The first sound must be at least this close.
_VOWELS = frozenset("aio")

_SPELLINGS: tuple[tuple[str, str], ...] = (
    (r"ph", "f"),
    (r"tch|ch", "C"),
    (r"sh|tion|sion", "S"),
    (r"th", "t"),
    (r"ck|q", "k"),
    (r"x", "ks"),
    (r"wh", "w"),
    (r"kn", "n"),
    (r"wr", "r"),
    (r"mb$", "m"),
    (r"dge?(?=[eiy])|dge$|ge$|g(?=[eiy])", "j"),
    (r"gh", ""),
    (r"c(?=[eiy])", "s"),
    (r"c", "k"),
    (r"a(?=[^aeiouy ]e\b)", "i"),
    (r"(?<=[^aeiouy ])e\b", ""),
    (r"h", ""),
    # Three kinds of vowel are enough: "ee/ay", "a" and "o/oo".
    (r"ai|ay|ea|ee|ei|ey|ie", "i"),
    (r"o[aouw]?|u[aeiouy]?|au|aw", "o"),
    (r"[eiy]+", "i"),
    (r"a+", "a"),
)
_RULES = tuple((re.compile(pattern), sound) for pattern, sound in _SPELLINGS)
_DOUBLED_RE = re.compile(r"([a-zA-Z])\1+")

# How far apart two sounds are, from 0 (same) to 1 (unrelated).
_CLOSE_SOUNDS: dict[frozenset[str], float] = {
    frozenset(pair): cost
    for pair, cost in (
        ("pb", 0.3),
        ("td", 0.3),
        ("kg", 0.3),
        ("vw", 0.1),
        ("sz", 0.2),
        ("sS", 0.3),
        ("jz", 0.3),
        ("Cj", 0.4),
        ("fp", 0.4),
        ("fv", 0.4),
        ("vb", 0.4),
        ("CS", 0.4),
        ("nm", 0.6),
    )
}
_SOFT_ENDINGS = frozenset("tdkgpb")


def sound_key(text: str) -> str:
    """Spell a name as rough sounds. "Paint" -> "pint", "bain" -> "bin"."""
    key = text.lower()
    for pattern, sound in _RULES:
        key = pattern.sub(sound, key)
    return _DOUBLED_RE.sub(r"\1", re.sub(r"[^a-zA-Z]", "", key))


def _swap(left: str, right: str) -> float:
    if left == right:
        return 0.0
    if left in _VOWELS and right in _VOWELS:
        return 0.4
    return _CLOSE_SOUNDS.get(frozenset((left, right)), 1.0)


def _skip(key: str, index: int) -> float:
    """Cost of a sound that only one side has. Soft final consonants vanish easily."""
    last = index == len(key) - 1
    if last and index > 0 and key[index] in _SOFT_ENDINGS:
        return 0.3
    return 0.5 if key[index] in _VOWELS else 1.0


def compare_sounds(left: str, right: str) -> float:
    """Compare two sound keys, from 1.0 (same) to 0.0."""
    row = [0.0]
    for j in range(len(right)):
        row.append(row[-1] + _skip(right, j))
    for i, sound in enumerate(left):
        new = [row[0] + _skip(left, i)]
        for j, other in enumerate(right):
            new.append(
                min(
                    row[j] + _swap(sound, other),
                    row[j + 1] + _skip(left, i),
                    new[j] + _skip(right, j),
                )
            )
        row = new
    return max(0.0, 1.0 - row[-1] / max(len(left), len(right)))


def sounds_like(heard: str, name: str) -> float:
    """Return 1.0 for the same sounds, down to 0.0 for nothing in common."""
    left, right = sound_key(heard), sound_key(name)
    if len(left) < 2 or len(right) < 2 or _swap(left[0], right[0]) > _FIRST_SOUND:
        return 0.0
    return compare_sounds(left, right)
