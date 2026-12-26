"""Turn spoken durations such as "an hour and a half" into seconds, and back."""

_UNITS: dict[str, int] = {
    "second": 1,
    "seconds": 1,
    "sec": 1,
    "secs": 1,
    "minute": 60,
    "minutes": 60,
    "min": 60,
    "mins": 60,
    "hour": 3600,
    "hours": 3600,
}
_ONES: dict[str, int] = {
    word: value
    for value, word in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
        ]
    )
}
_TENS: dict[str, int] = {
    word: value * 10
    for value, word in enumerate(
        ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"],
        start=2,
    )
}


def _parse_number(words: list[str]) -> float | None:
    """Parse the words in front of a unit, e.g. ["twenty", "five"] or ["half", "an"]."""
    if words[-2:] == ["a", "half"] and len(words) > 3 and words[-3] == "and":
        whole = _parse_number(words[:-3])
        return None if whole is None else whole + 0.5
    if words in (["a"], ["an"]):
        return 1
    if words in (["half", "a"], ["half", "an"], ["half"]):
        return 0.5
    if len(words) == 1:
        word = words[0]
        if word.isascii() and word.isdigit() and len(word) <= 5:
            return int(word)
        return _ONES.get(word, _TENS.get(word))
    if len(words) == 2 and words[0] in _TENS and 1 <= _ONES.get(words[1], 0) <= 9:
        return _TENS[words[0]] + _ONES[words[1]]
    return None


def parse_duration(text: str) -> int | None:
    """Return whole seconds for a normalized phrase, or None if any word is unclear.

    Every word must be understood. "1 5 minutes" (from "1.5 minutes") returns None
    instead of guessing.
    """
    total = 0.0
    pending: list[str] = []
    last_unit: int | None = None
    for word in text.split():
        unit = _UNITS.get(word)
        if unit is None:
            pending.append(word)
            continue
        if last_unit is not None and pending[:1] == ["and"]:
            pending = pending[1:]
        number = _parse_number(pending)
        if number is None:
            return None
        total += number * unit
        last_unit = unit
        pending = []
    if last_unit is None:
        return None
    if pending == ["and", "a", "half"]:
        total += last_unit / 2
    elif pending:
        return None
    seconds = round(total)
    return seconds if seconds >= 1 else None


def say_duration(seconds: float) -> str:
    """Describe seconds the way a person would say them."""
    whole = max(0, round(seconds))
    parts = []
    for name, size in (("hour", 3600), ("minute", 60), ("second", 1)):
        count, whole = divmod(whole, size)
        if count:
            parts.append(f"{count} {name}{'' if count == 1 else 's'}")
    return " and ".join(parts) if parts else "less than a second"
