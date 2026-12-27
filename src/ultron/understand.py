"""Work out what a spoken sentence means, on top of the strict rule router.

The order matters. Exact phrases win, then sentences with free text (search, timer,
open), then two commands joined by "and", and only then close matches. A close match
never runs a risky action on its own: it comes back as status "ask".
"""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher

from ultron.actions import Action, ActionType, parse_action, safe_parse
from ultron.apps import AppCatalog
from ultron.boxes import box_words
from ultron.config import Config
from ultron.durations import parse_duration
from ultron.meaning import CLOSE, OPEN, MeaningMatcher
from ultron.router import RuleRouter, normalize, strip_leading_fillers
from ultron.sounds import SOUND_SCORE, sounds_like
from ultron.targets import read_number, split_role

RUN_SCORE = 0.84
ASK_SCORE = 0.72
_CLOSE_TARGET_SCORE = 0.6
# Limits for matching by meaning, chosen on older test sentences.
MEANING_SCORE = 0.70
_MEANING_OVER_TALK = 0.12
_MEANING_OVER_RIVAL = 0.03
_MEANING_MAX_WORDS = 14
_SURE_TALK = 0.8
_CLEAR_LEAD = 0.05
_MAX_STEPS = 3

# Each phrase is compared after dropping small words, so "turn volume down" also
# covers "turn the volume down please".
_PHRASES: tuple[tuple[dict[str, str], tuple[str, ...]], ...] = (
    (
        {"action": "new_tab"},
        (
            "new tab",
            "open new tab",
            "open another tab",
            "give me new tab",
            "another tab",
        ),
    ),
    (
        {"action": "close_tab"},
        ("close tab", "close current tab", "get rid of tab", "shut tab"),
    ),
    (
        {"action": "volume", "change": "up"},
        (
            "volume up",
            "turn up volume",
            "turn volume up",
            "increase volume",
            "raise volume",
            "turn it up",
            "too quiet",
            "its too quiet",
            "louder",
            "make it louder",
            "sound up",
            "turn up sound",
            "turn sound up",
        ),
    ),
    (
        {"action": "volume", "change": "down"},
        (
            "volume down",
            "turn down volume",
            "turn volume down",
            "decrease volume",
            "lower volume",
            "reduce volume",
            "turn it down",
            "too loud",
            "its too loud",
            "quieter",
            "make it quieter",
            "sound down",
            "turn down sound",
            "turn sound down",
        ),
    ),
    (
        {"action": "volume", "change": "mute"},
        (
            "mute",
            "unmute",
            "mute sound",
            "unmute sound",
            "mute volume",
            "unmute volume",
            "mute computer",
            "unmute computer",
            "turn off sound",
        ),
    ),
    (
        {"action": "media", "control": "play_pause"},
        (
            "pause",
            "resume",
            "play music",
            "pause music",
            "resume music",
            "pause song",
            "resume song",
            "play song",
            "pause video",
            "resume video",
            "play video",
            "continue playing",
            "unpause",
        ),
    ),
    (
        {"action": "media", "control": "stop"},
        ("stop music", "stop song", "stop playing", "stop video", "stop playback"),
    ),
    (
        {"action": "media", "control": "next"},
        (
            "next song",
            "next track",
            "skip song",
            "skip track",
            "play next song",
            "next video",
            "skip to next song",
            "go to next song",
        ),
    ),
    (
        {"action": "media", "control": "previous"},
        (
            "previous song",
            "previous track",
            "go back to previous track",
            "last song",
            "play previous song",
            "go back to previous song",
            "go back to last song",
            "go to previous song",
            "previous video",
        ),
    ),
    (
        {"action": "scroll", "direction": "down"},
        ("scroll down", "scroll further down", "page down"),
    ),
    (
        {"action": "scroll", "direction": "up"},
        ("scroll up", "scroll back up", "page up"),
    ),
    (
        {"action": "scroll", "direction": "top"},
        (
            "scroll to top",
            "scroll to top of page",
            "go to top",
            "go to top of page",
            "scroll all way up",
            "back to top",
        ),
    ),
    (
        {"action": "scroll", "direction": "bottom"},
        (
            "scroll to bottom",
            "scroll to bottom of page",
            "go to bottom",
            "go to bottom of page",
            "scroll all way down",
            "scroll to end",
        ),
    ),
    (
        {"action": "navigate", "where": "back"},
        ("go back", "back", "go back one page", "previous page", "go to previous page"),
    ),
    (
        {"action": "navigate", "where": "forward"},
        ("go forward", "forward", "go forward one page"),
    ),
    (
        {"action": "navigate", "where": "refresh"},
        ("refresh", "reload", "refresh page", "reload page", "refresh tab", "reload tab"),
    ),
    (
        {"action": "navigate", "where": "next_tab"},
        ("next tab", "go to next tab", "switch tab", "switch tabs", "switch to next tab"),
    ),
    (
        {"action": "navigate", "where": "previous_tab"},
        ("previous tab", "go to previous tab", "switch to previous tab"),
    ),
    (
        {"action": "navigate", "where": "reopen_tab"},
        ("reopen tab", "reopen closed tab", "reopen last tab", "bring back closed tab"),
    ),
    (
        {"action": "zoom", "change": "in"},
        ("zoom in", "make text bigger", "make page bigger"),
    ),
    (
        {"action": "zoom", "change": "out"},
        ("zoom out", "make text smaller", "make page smaller"),
    ),
    (
        {"action": "zoom", "change": "reset"},
        ("reset zoom", "normal zoom", "zoom to normal", "actual size"),
    ),
    (
        {"action": "numbers", "command": "show"},
        (
            "show numbers",
            "show me numbers",
            "show number",
            "numbers",
            "number everything",
            "what can i click",
        ),
    ),
    (
        {"action": "numbers", "command": "hide"},
        ("hide numbers", "remove numbers", "clear numbers", "no numbers"),
    ),
    (
        {"action": "window", "command": "minimize"},
        ("minimize", "minimise", "minimize window", "minimise window"),
    ),
    (
        {"action": "window", "command": "maximize"},
        (
            "maximize",
            "maximise",
            "maximize window",
            "maximise window",
            "make window bigger",
            "full size window",
            "full screen",
            "make window full screen",
            "go full screen",
        ),
    ),
    (
        {"action": "window", "command": "close"},
        ("close window", "close app", "close program", "close application"),
    ),
    (
        {"action": "window", "command": "switch"},
        (
            "switch window",
            "switch windows",
            "switch app",
            "switch apps",
            "switch to other window",
            "go to other window",
            "other window",
            "next window",
            "previous window",
            "go to previous window",
        ),
    ),
    (
        {"action": "window", "command": "show_desktop"},
        (
            "show desktop",
            "go to desktop",
            "minimize everything",
            "hide everything",
            "minimize all windows",
            "hide all windows",
        ),
    ),
    ({"action": "edit", "command": "copy"}, ("copy", "copy text", "copy selection")),
    ({"action": "edit", "command": "paste"}, ("paste", "paste text", "paste here")),
    ({"action": "edit", "command": "undo"}, ("undo", "undo last change")),
    ({"action": "edit", "command": "redo"}, ("redo", "redo last change")),
    ({"action": "edit", "command": "select_all"}, ("select all", "select everything")),
    (
        {"action": "edit", "command": "save"},
        ("save", "save file", "save document", "save my work"),
    ),
    ({"action": "edit", "command": "enter"}, ("press enter", "hit enter")),
    (
        {"action": "screenshot"},
        (
            "screenshot",
            "take screenshot",
            "capture screen",
            "grab screenshot",
            "get screenshot",
            "take screen shot",
            "take picture of screen",
        ),
    ),
    (
        {"action": "lock_pc"},
        ("lock computer", "lock pc", "lock screen", "lock laptop", "lock windows"),
    ),
    (
        {"action": "tell", "topic": "time"},
        (
            "what time is it",
            "what is the time",
            "tell me the time",
            "current time",
            "time",
            "what is the time now",
            "do you know what time it is",
        ),
    ),
    (
        {"action": "tell", "topic": "date"},
        (
            "what is the date",
            "what is the date today",
            "what is todays date",
            "what day is it",
            "what day is it today",
            "todays date",
            "what is today",
            "tell me the date",
            "date",
            "what day is today",
        ),
    ),
    (
        {"action": "tell", "topic": "battery"},
        (
            "battery",
            "battery level",
            "battery status",
            "how much battery is left",
            "how much battery do i have",
            "how much battery do i have left",
            "what is my battery level",
            "what is the battery",
            "check battery",
            "battery percentage",
            "what is my battery percentage",
            "how much charge is left",
            "is my laptop charging",
            "is it charging",
        ),
    ),
    (
        {"action": "tell", "topic": "timer"},
        (
            "how long is left",
            "how much time is left",
            "how long left on timer",
            "how much time is left on timer",
            "how long is left on timer",
            "check timer",
            "timer status",
        ),
    ),
    (
        {"action": "cancel_timer"},
        (
            "cancel timer",
            "stop timer",
            "delete timer",
            "clear timer",
            "cancel timers",
            "cancel all timers",
            "cancel reminder",
        ),
    ),
    (
        {"action": "help"},
        (
            "help",
            "what can you do",
            "what can i say",
            "show commands",
            "list commands",
            "help me",
        ),
    ),
    (
        {"action": "repeat"},
        (
            "repeat",
            "repeat that",
            "say that once more",
            "one more time",
            "say that again",
            "say it again",
            "what did you say",
            "come again",
        ),
    ),
    (
        {"action": "exit"},
        ("goodbye", "good bye", "bye", "stop listening", "go to sleep", "exit", "quit"),
    ),
)

# What people say -> name used in [apps] or [sites] of config.toml.
_NAME_ALIASES: dict[str, str] = {
    "google chrome": "chrome",
    "chrome browser": "chrome",
    "brave browser": "brave",
    "calc": "calculator",
    "note pad": "notepad",
    "file explorer": "explorer",
    "files": "explorer",
    "windows explorer": "explorer",
    "vs code": "vscode",
    "v s code": "vscode",
    "visual studio code": "vscode",
    "you tube": "youtube",
    "git hub": "github",
    "google mail": "gmail",
}

_SMALL_WORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "this",
        "that",
        "these",
        "my",
        "me",
        "it",
        "please",
        "now",
        "just",
        "some",
        "right",
        "current",
    ]
)
# A sentence with one of these is never "close to" a command. "Delete everything" is
# one letter pattern away from "select everything", and must not run it.
_NEVER_GUESS = frozenset(
    [
        "delete",
        "erase",
        "remove",
        "format",
        "uninstall",
        "shut",
        "shutdown",
        "restart",
        "reboot",
        "send",
        "buy",
        "pay",
        "dont",
        "never",
    ]
)
# The meaning model cannot hear "don't": to it, "don't lock the computer" is very close
# to "lock the computer". Sentences with these words never reach it.
_NEGATIVE = frozenset(
    [
        "dont",
        "not",
        "no",
        "never",
        "nevermind",
        "wont",
        "didnt",
        "doesnt",
        "shouldnt",
        "wouldnt",
        "cancel",
        "without",
        "nobody",
        "nothing",
        "forget",
        "leave",
    ]
)
_TAKEN_BACK_RE = re.compile(
    r" (?:never ?mind|cancel that|forget it|dont do that|leave it|scratch that|"
    r"(?:actually |oh |wait )?no(?: dont)?)$| (?:actually|wait) no "
)
_OPEN_RE = re.compile(r"^(open up|open|launch|start up|start|run|go to|visit) (.+)$")
# Looser wordings count only when an exact known name follows: "I need the calculator"
# opens it, "I need the keys" does nothing.
_LOOSE_OPEN_RE = re.compile(
    r"^(?:fire up|pull up|bring up|boot up|load|load up|show me|show|get me|give me|"
    r"take me to|go on to|switch to|i need|i want|i want to open|i need to open|"
    r"lets open|lets go to|head to|check) (.+)$"
)
_AROUND_OPEN_RE = re.compile(
    r"^(?:get (.+) (?:running|going|open|started)|(?:put|get) (.+) (?:on|up on) (?:the |my )?screen)$"
)
_SWITCH_RE = re.compile(
    r"^(?:switch (?:back )?to|(?:go|come|get|take me) back to) (.+?)(?: windows?)?$"
)
_CLOSE_RE = re.compile(
    r"^(?:close down|close|quit|exit|shut down|shut|end|kill) (?:all )?(.+?)(?: windows?)?$"
)
# "Type hello in the search box". The last word must name a box, so that "type see you
# in the office" is still typed word for word.
_BOX_KIND = (
    r"(?:(?:text|input|search)\s?)?(?:box|field|area)|textbox|input(?:\s+tab|\s+bar)?|"
    r"(?:search|address|url|message|chat)\s+(?:bar|tab)|search"
)
_BOX_NAME = (
    rf"(?:the\s+|my\s+|this\s+|that\s+)?(?P<box>(?:\S+\s+){{0,4}}?(?:{_BOX_KIND}))"
)
# "Right" is how speech-to-text often spells "write". It is safe here only because the
# sentence must also name a box.
_VERB = r"(?:type|write|right|enter|put)"
_POLITE = r"(?:[\s,]+(?:please|now|for\s+me|thanks|thank\s+you))*"
_BOX_RES = (
    re.compile(
        rf"^{_VERB}\s+(?P<text>.+)\s+(?:in|into|inside|on)\s+{_BOX_NAME}{_POLITE}"
        r"(?P<enter>[,.]?\s+(?:and|then|and\s+then)\s+(?:press|hit)\s+enter)?"
        rf"{_POLITE}"
        r"(?P<undo>[\s,.]+(?:never\s?mind|cancel\s+that|forget\s+it|actually\s+no\b.*))?$",
        re.IGNORECASE,
    ),
    re.compile(
        rf"^(?:in|into)\s+{_BOX_NAME}[\s,]+{_VERB}\s+(?P<text>.+?)"
        r"(?P<enter>[,.]?\s+(?:and|then|and\s+then)\s+(?:press|hit)\s+enter)?"
        r"(?P<undo>[\s,.]+(?:never\s?mind|cancel\s+that|forget\s+it|actually\s+no\b.*))?$",
        re.IGNORECASE,
    ),
)
_REASON_RE = re.compile(r" (?:because|cause|so that|so i|i want|i need|i have) .+$")
# Politeness and small talk around a command, removed before matching.
_LEAD_RE = re.compile(
    r"^(?:kindly|sorry|oops|oh|actually|so|well|alright|just|hi|hello|quickly|bhai|yaar|"
    r"yeah|yes|okay|ok|now|go ahead and|please go ahead and|"
    r"i want you to|i need you to|i would like you to|id like you to|will you|"
    r"can you|could you|would you|please) "
)
# "Close. Go ahead and close the calculator": the first word was a false start.
_FALSE_START_RE = re.compile(
    r"^(open|close|launch|start|quit|type|search)\b[\s,.!?]+(?=.*\b\1\b)", re.IGNORECASE
)
_TAIL_RE = re.compile(
    r" (?:for me|for a second|for a minute|for a bit|thanks|thank you|yaar|yar|na|bhai|ji|once|quickly|a bit|a little|"
    r"a little bit|real quick|right now|now|please|will you|would you|can you)$"
)
_NAME_TRIM_RE = re.compile(
    r"^(?:(?:the|my|a) )?(.+?)(?: (?:app|application|website|site|page|com|dot com))?$"
)
_JOIN_RE = re.compile(
    r"[\s,;.!?]+(?:and\s+then|and|then)\s+|[,;.!?]+\s+", re.IGNORECASE
)
# After opening an app, "right hello" is "write hello": the two sound the same.
_THEN_WRITE_RE = re.compile(r"^(?:write|right|typed|types)[\s,]+(.+)$", re.IGNORECASE)
_AND_RE = re.compile(r"\b(?:and|then)\b", re.IGNORECASE)
_CLAUSE_RE = re.compile(r"[,.;!?]+\s+")
# "Click" is short and is often heard as something close to it.
_CLICK_WORD = r"(?:click|clicked|clicks|klick|clique)"
_CLICK_RE = re.compile(
    rf"^(?:(?P<how>double|right|left|single) )?{_CLICK_WORD}(?: (?:on|at))? (?P<name>.+)$"
)
_TAP_RE = re.compile(r"^(?:tap|press|select|choose)(?: on)? (?P<name>.+)$")
# These start too many ordinary sentences, so the thing must be named as a button.
_PRESS_RE = re.compile(
    r"^(?:push|hit|open|go to|show)(?: on)? (?P<name>.+ (?:button|link|menu|icon|option|checkbox))$"
)
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth",
             "ninth", "tenth")
_ORDINAL_RE = re.compile(rf"^({'|'.join(_ORDINALS)}) (.+)$")
# "Right" is also a filler word ("alright, right..."), so this is not in _PHRASES.
_SNAP_RE = re.compile(
    r"^(?:snap|move|put|push|dock)(?: (?:the|this|my))?(?: (?:window|it|app))?"
    r"(?: (?:to|on))?(?: the)? (?P<side>left|right)(?: (?:side|half))?(?: of (?:the )?screen)?$"
)
_WAIT_RE = re.compile(r" (?:no wait|wait no|no no|actually no|never mind|dont)$")
_NO_NAME = frozenset(["it", "this", "that", "there", "here", "something", "on it", "one"])
_KEYS = {
    "escape": "esc", "esc": "esc", "tab": "tab", "space": "space", "spacebar": "space",
    "space bar": "space", "up": "up", "down": "down", "left": "left", "right": "right",
    "home": "home", "end": "end",
}
_KEY_RE = re.compile(
    rf"^(?:press|hit) (?:the )?(?P<key>{'|'.join(sorted(_KEYS, key=len, reverse=True))})"
    r"(?: (?:arrow|key|arrow key|button))?(?: (?P<times>.+?)(?: times)?)?$"
)
# "Get rid of" was heard as "Gatorade of". Only counts with the name of an app.
_GET_RID_RE = re.compile(
    r"^(?:get rid|got rid|get red|get read|get ride|get a ride|gatorade|getorade) of (.+)$"
)
# "Write how are you" means type it. "Write to mum" and "write a poem" do not.
_WRITE_RE = re.compile(
    r"^write[\s,]+(?!(?:a|an|the|to|about|me|my|down|back|off|it|this|that|something|up|in|on|"
    r"for|code|some|him|her|them|us|your|our|and)\b)(?=\S)",
    re.IGNORECASE,
)
_RIGHT_RE = re.compile(r"^right[\s,]+(\S+\s+\S.*)$", re.IGNORECASE)
# Apps for writing. "Type see you in Chrome" is still typed word for word.
_WRITING_APPS = frozenset(
    ["notepad", "note pad", "notepad++", "word", "wordpad", "onenote", "sticky notes", "obsidian"]
)
_IN_APP_RE = re.compile(
    r"^(?:type|write|right)[\s,]+(?P<text>.+?)[\s,]+(?:in|into|inside|on)\s+(?:the\s+|my\s+)?"
    rf"(?P<app>{'|'.join(re.escape(name) for name in _WRITING_APPS)}){_POLITE}$",
    re.IGNORECASE,
)
_WRITE_DOWN_RE = re.compile(r"^(?:write|note)\s+down\s+(.+)$", re.IGNORECASE)
_TIMER_RES = (
    re.compile(
        r"^(?:(?:set|start|create|make|put|give|get|run) )?(?:me )?(?:a |an |another |the )?"
        r"timer (?:for |of )?(?P<time>.+)$"
    ),
    re.compile(
        r"^(?:set|start|create|make|put|give|get|run) (?:me )?(?:a |an |another )?(?P<time>.+) timer$"
    ),
    re.compile(r"^(?P<time>.+) timer$"),
    re.compile(r"^remind me (?:in|after) (?P<time>.+?) to (?P<label>.+)$"),
    re.compile(r"^remind me to (?P<label>.+) (?:in|after) (?P<time>.+)$"),
    re.compile(r"^remind me (?:in|after) (?P<time>.+)$"),
    re.compile(r"^wake me(?: up)? (?:in|after) (?P<time>.+)$"),
)
_TIMER_START_RE = re.compile(
    r"^(?:(?:set|start|create|make|put) (?:me )?(?:a |an |another |the )?timer|remind me)\b"
)
_SEARCH_RES = (
    # "Search X in the search bar and enter". The end is often misheard: "bar" as "by",
    # "and enter" as "and dull". Searching presses Enter anyway.
    (
        (
            r"search[\s,]+(?:for\s+)?(?P<q>.+?)\s+(?:in|on|into)\s+(?:the\s+)?search\s+"
            r"(?:box|bar|by|field)(?:[\s,]+and\b.{0,20})?"
        ),
        "search_here",
    ),
    (
        r"(?:search|find|look)\s+(?:up\s+|for\s+|me\s+)?(?P<q>.+?)\s+on\s+youtube",
        "search_youtube",
    ),
    (
        r"search\s+(?:the\s+)?(?:web|internet|net|online|google)\s+for\s+(?P<q>.+)",
        "web_search",
    ),
    (
        r"search\s+(?:online\s+)?for\s+(?P<q>.+?)(?:\s+on\s+google|\s+online)?",
        "search_here",
    ),
    (r"google\s+(?!(?:chrome|mail)\b)(?:for\s+)?(?P<q>.+)", "web_search"),
    (r"look\s+up\s+(?P<q>.+?)(?:\s+on\s+google|\s+online)?", "web_search"),
    (r"search\s+youtube\s+(?P<q>.+)", "search_youtube"),
    (r"search\s+(?:the\s+web|google|online)\s+(?P<q>.+)", "web_search"),
    # "Search lofi music": in the live test, "for" was left out every time.
    (r"search[\s,]+(?!for\b|in\b|through\b)(?P<q>.+)", "search_here"),
)
_SEARCH_PATTERNS = tuple(
    (re.compile(rf"^{pattern}$", re.IGNORECASE), action)
    for pattern, action in _SEARCH_RES
)

# Longer answers that start with yes: "yes please close it". Short words are the ones
# most often misheard, so every natural longer form should work.
_YES_STARTS = frozenset(
    ["yes", "yeah", "yep", "yup", "ya", "yah", "sure", "okay", "ok"]
)
_YES = frozenset(
    [
        "yes",
        "yeah",
        "yep",
        "yup",
        "sure",
        "ok",
        "okay",
        "correct",
        "right",
        "confirm",
        "confirmed",
        "absolutely",
    ]
) | {
    "do it",
    "go ahead",
    "yes please",
    "please do",
    "of course",
    "go ahead and do it",
    "do that",
    "yes yes",
    "ya",
    "yah",
    "haan",
    "ha",
}
_NO = frozenset(["no", "nope", "nah", "cancel", "stop", "dont", "wrong"]) | {
    "never mind",
    "do not",
    "no thanks",
    "forget it",
    "leave it",
}


@dataclass(frozen=True)
class Understanding:
    """What Ultron thinks was meant.

    status is one of: ok, ask, refused, empty, unknown, unknown_name, unclear_time,
    which (name holds the choices) or close_site.
    """

    status: str
    actions: tuple[Action, ...] = ()
    rule: str = ""
    name: str = ""


def _tidy(norm: str) -> str:
    """Remove politeness from both ends: "kindly open chrome for me" -> "open chrome"."""
    while True:
        shorter = _TAIL_RE.sub("", _LEAD_RE.sub("", norm))
        if shorter == norm:
            return norm
        norm = shorter


def _merge_site_search(actions: tuple[Action, ...]) -> tuple[Action, ...]:
    """ "Open YouTube and search for lofi": the results page is all that is needed.

    The page would still be loading when the search starts, so it would miss it.
    """
    if len(actions) == 2:
        first, second = actions
        opens_youtube = first.args.get("site") == "youtube"
        if opens_youtube and second.args.get("scope") == "here":
            query = second.args["query"]
            return (parse_action({"action": "search_youtube", "query": query}),)
    return actions


def _drop_false_start(text: str) -> str:
    """Remove a lone verb that is said again: "Close. Close Paint" -> "Close Paint"."""
    rest = strip_leading_fillers(text)
    match = _FALSE_START_RE.match(rest)
    if match and re.match(r"^\w+\s*[,.!?]", rest):
        again = rest[match.end() :]
        # "Search, rain sound in search bar" only mentions the word a second time.
        if _tidy(normalize(again)).startswith(match[1].lower() + " "):
            return again
    return text


def _canon(norm: str) -> str:
    text = f" {norm} ".replace(" what is ", " whats ").replace(" for me ", " ")
    text = text.replace(" thank you ", " ").replace(" thanks ", " ")
    return " ".join(word for word in text.split() if word not in _SMALL_WORDS)


def _similar(left: str, right: str) -> float:
    return SequenceMatcher(None, left, right, autojunk=False).ratio()


def is_risky(action: Action) -> bool:
    """Actions that could lose work, change a document or send something by mistake."""
    if action.kind in (
        ActionType.CLOSE_APP,
        ActionType.CLOSE_TAB,
        ActionType.LOCK_PC,
        ActionType.EXIT,
    ):
        return True
    if action.kind is ActionType.WINDOW:
        return action.args["command"] == "close"
    return action.kind is ActionType.EDIT


def _always_ask(action: Action) -> bool:
    if action.kind is ActionType.CLOSE_APP:
        return True
    return action.kind is ActionType.WINDOW and action.args["command"] == "close"


def parse_answer(text: str) -> bool | None:
    """Read a yes/no answer. None means it was neither."""
    words = re.sub(r"[^\w\s]", "", text.lower().replace("’", "'")).split()
    if words[:1] == ["ultron"]:
        words = words[1:]
    phrase = " ".join(words)
    # "No" is checked first, so "no, do it later" is never read as a yes.
    if phrase in _NO or words[:1] in (["no"], ["dont"], ["nope"]):
        return False
    if phrase in _YES or (
        words[:1]
        and words[0] in _YES_STARTS
        and len(words) <= 5
        and not _NO & set(words)
    ):
        return True
    return None


class Understander:
    """Turn one utterance into validated actions, a question, or a clear refusal."""

    def __init__(
        self,
        apps: Iterable[str],
        sites: Iterable[str] = (),
        catalog: AppCatalog | None = None,
        meaning: MeaningMatcher | None = None,
    ) -> None:
        self._meaning = meaning
        self._catalog = catalog or AppCatalog()
        self._installed = {
            said: parse_action({"action": "open_app", "app": name})
            for said, name in self._catalog.spoken_names().items()
        }
        self._router = RuleRouter()
        self._phrases: dict[str, Action] = {}
        for payload, phrases in _PHRASES:
            action = parse_action(dict(payload))
            for phrase in phrases:
                self._phrases[_canon(normalize(phrase))] = action
        self._names: dict[str, Action] = {}
        for app in apps:
            self._names[normalize(app)] = parse_action(
                {"action": "open_app", "app": app}
            )
        for site in sites:
            self._names[normalize(site)] = parse_action(
                {"action": "open_site", "site": site}
            )
        for alias, target in _NAME_ALIASES.items():
            if target in self._names:
                self._names.setdefault(alias, self._names[target])

    @classmethod
    def from_config(
        cls,
        config: Config,
        catalog: AppCatalog | None = None,
        meaning: MeaningMatcher | None = None,
    ) -> "Understander":
        """Build from the [apps] and [sites] tables and the installed apps."""
        return cls(config.apps, config.sites, catalog, meaning)

    def understand(self, text: str) -> Understanding:
        """Understand a whole utterance, which may hold up to three commands."""
        text = _drop_false_start(text)
        if _WRITE_RE.match(strip_leading_fillers(text).lstrip()):
            text = _WRITE_RE.sub("type ", strip_leading_fillers(text).lstrip())
        norm = normalize(text)
        if not norm:
            return Understanding("empty", rule="empty")

        result = self._exact(text, norm)
        if result is None and _TAKEN_BACK_RE.search(norm):
            result = Understanding("refused", rule="taken back")
        if result is None:
            result = self._joined(text, close=False)
        if result is None:
            result = self._close(norm)
        if result is None:
            result = self._joined(text, close=True)
        if result is None:
            result = self._explain(norm)
        if result.status == "unknown" and not result.rule:
            result = (
                self._meaning_joined(text)
                or self._one_clause(text)
                or self._by_meaning(norm)
                or self._bare_name(norm)
                or self._heard_right(text)
                or result
            )
        if result.status == "ok" and any(_always_ask(a) for a in result.actions):
            return Understanding("ask", result.actions, result.rule)
        return result

    def _heard_right(self, text: str) -> Understanding | None:
        """ "Right, how are you?" is probably "write how are you". Ask."""
        match = _RIGHT_RE.match(text.strip().rstrip(". "))
        if match is None:
            return None
        action = safe_parse({"action": "type_text", "text": match[1]})
        return Understanding("ask", (action,), "right <text>")

    def _exact(self, text: str, norm: str) -> Understanding | None:
        tidy = _tidy(norm)
        phrase = _canon(tidy)
        action = self._phrases.get(phrase)
        if action is not None:
            return Understanding("ok", (action,), phrase)

        boxed = self._in_box(text)
        if boxed is not None:
            return boxed

        in_app = self._in_app(text)
        if in_app is not None:
            return in_app

        noted = _WRITE_DOWN_RE.match(strip_leading_fillers(text).strip().rstrip(". "))
        if noted:
            action = safe_parse({"action": "type_text", "text": noted[1]})
            return self._from_router(action, "write down <text>")

        if norm.startswith(("cancel ", "stop ")):
            # "Cancel the timer, I don't need it" is a command, not a second thought.
            first = _CLAUSE_RE.split(strip_leading_fillers(text))[0]
            if first != text and _canon(_tidy(normalize(first))) in self._phrases:
                return self._one_clause(text)

        routed = self._router.route(text)
        if routed.action is not None:
            return self._from_router(routed.action, routed.matched_rule or "")

        for finder in (
            self._search,
            self._snap,
            self._key,
            self._click,
            self._timer,
            self._switch_named,
            self._open,
            self._close_named,
        ):
            found = finder(text, tidy)
            if found is not None:
                return found
        return None

    def _from_router(self, action: Action, rule: str) -> Understanding:
        if action.kind is ActionType.NONE:
            refused = action.args.get("reason") == "negation"
            return Understanding("refused" if refused else "unknown", rule=rule)
        if action.kind is ActionType.OPEN_APP and action not in self._names.values():
            return Understanding("unknown_name", rule=rule, name=action.args["app"])
        return Understanding("ok", (action,), rule)

    def _in_box(self, text: str) -> Understanding | None:
        original = strip_leading_fillers(text).strip().rstrip(".?! ")
        for pattern in _BOX_RES:
            match = pattern.match(original)
            if match is None:
                continue
            if match["undo"]:
                return Understanding("refused", rule="taken back")
            payload = {"action": "type_in_box", "text": match["text"].strip(' ,"“”')}
            if normalize(match["text"]) in ("it", "this", "that", "something"):
                return Understanding("unknown", rule="type <text> in <box>")
            name = box_words(match["box"])
            if name:
                payload["box"] = name
            action = safe_parse(payload)
            if action.kind is ActionType.NONE:
                return Understanding("unknown", rule="type <text> in <box>")
            actions = (action,)
            if match["enter"]:
                actions += (parse_action({"action": "edit", "command": "enter"}),)
            return Understanding("ok", actions, "type <text> in <box>")
        return None

    def _in_app(self, text: str) -> Understanding | None:
        """ "Write how are you in Notepad"."""
        match = _IN_APP_RE.match(strip_leading_fillers(text).strip().rstrip(".?!, "))
        if match is None:
            return None
        opening = self._named(normalize(match["app"]), "type <text> in <app>")
        if opening is None or [a.kind for a in opening.actions] != [ActionType.OPEN_APP]:
            return None
        payload = {"text": match["text"].strip(' ,"\u201c\u201d'), "app": opening.actions[0].args["app"]}
        action = safe_parse({"action": "type_text", **payload})
        return self._from_router(action, "type <text> in <app>")

    def _search(self, text: str, norm: str) -> Understanding | None:
        original = strip_leading_fillers(text).strip().rstrip(".?!, ")
        for candidate in (original, norm):
            for pattern, kind in _SEARCH_PATTERNS:
                match = pattern.match(candidate)
                if match:
                    payload = {"action": kind, "query": match["q"]}
                    said_where = re.search(
                        r"\bon google$|\bonline\b", candidate, re.IGNORECASE
                    )
                    if kind == "search_here":
                        payload["action"] = "web_search"
                        if not said_where:
                            payload["scope"] = "here"
                    action = safe_parse(payload)
                    return self._from_router(action, f"{kind} <query>")
        return None

    def _snap(self, _text: str, norm: str) -> Understanding | None:
        match = _SNAP_RE.match(norm)
        if match is None:
            return None
        action = parse_action({"action": "window", "command": match["side"]})
        return Understanding("ok", (action,), "snap <side>")

    def _key(self, _text: str, norm: str) -> Understanding | None:
        match = _KEY_RE.match(norm)
        if match is None:
            return None
        payload = {"action": "press_key", "key": _KEYS[match["key"]]}
        if match["times"]:
            times = {"once": 1, "twice": 2, "thrice": 3}.get(
                match["times"], read_number(match["times"])
            )
            if times is None:
                return None
            payload["times"] = str(times)
        action = safe_parse(payload)
        if action.kind is ActionType.NONE:
            return None
        return Understanding("ok", (action,), "press <key>")

    def _click(self, text: str, norm: str) -> Understanding | None:
        """ "Click the Sign in button", "double click Downloads", "click the second link"."""
        match = _CLICK_RE.match(norm) or _TAP_RE.match(norm) or _PRESS_RE.match(norm)
        if match is None or _TAKEN_BACK_RE.search(norm) or _WAIT_RE.search(norm):
            return None
        for join in _JOIN_RE.finditer(text):
            if self._part(text[join.end() :], close=False) is not None:
                return None  # "Click File and click Save" is two commands.
        name = re.sub(r"^(?:the|a|an) ", "", match["name"])
        payload = {"action": "click"}
        ordinal = _ORDINAL_RE.match(name)
        if ordinal:
            payload["nth"] = str(_ORDINALS.index(ordinal[1]) + 1)
            name = ordinal[2]
        if name in _NO_NAME:
            return Understanding("unknown", rule="click <name>")
        if match.re is _TAP_RE and not ordinal and not split_role(name)[1]:
            if len(name.split()) > 3:
                return None  # "Choose a good name for my project" is just talk.
            if self._close(norm) is not None:
                return None  # "Press entered" was meant to be "press enter".
        payload["target"] = name
        how = match.groupdict().get("how")
        if how in ("double", "right"):
            payload["how"] = how
        action = safe_parse(payload)
        if action.kind is ActionType.NONE:
            return None
        return Understanding("ok", (action,), "click <name>")

    def _timer(self, _text: str, norm: str) -> Understanding | None:
        for pattern in _TIMER_RES:
            match = pattern.match(norm)
            seconds = parse_duration(match["time"]) if match else None
            if match is None or seconds is None:
                continue
            payload = {"action": "set_timer", "seconds": str(seconds)}
            label = match.groupdict().get("label")
            if label:
                payload["label"] = label
            action = safe_parse(payload)
            if action.kind is not ActionType.NONE:
                return Understanding("ok", (action,), "timer <time>")
        return None

    def _open(self, _text: str, norm: str) -> Understanding | None:
        match = _OPEN_RE.match(norm)
        wanted = match[2] if match else None
        if wanted is None:
            loose = _LOOSE_OPEN_RE.match(norm) or _AROUND_OPEN_RE.match(norm)
            if not loose:
                return None
            wanted = next(group for group in loose.groups() if group)
        wanted = _REASON_RE.sub("", wanted)
        return self._named(wanted, "open <name>")

    def _switch_named(self, _text: str, norm: str) -> Understanding | None:
        """ "Switch back to Claude" shows the window that is open already."""
        match = _SWITCH_RE.match(norm)
        found = (
            self._lookup(_trim_name(match[1]), "switch to <name>") if match else None
        )
        if found is None or found.status != "ok":
            return found
        if found.actions[0].kind is ActionType.OPEN_SITE:
            return found
        return Understanding("ok", (_to_switch(found.actions[0]),), found.rule)

    def _close_named(self, _text: str, norm: str) -> Understanding | None:
        rid = _GET_RID_RE.match(norm)
        match = rid or _CLOSE_RE.match(norm)
        if not match:
            return None
        found = self._named(_REASON_RE.sub("", match[1]), "close <name>")
        if rid and (found is None or found.status != "ok"):
            return None  # "Get rid of this headache".
        if found is None or found.status != "ok":
            return found
        if any(action.kind is ActionType.OPEN_SITE for action in found.actions):
            return Understanding("close_site", rule=found.rule)
        return Understanding("ok", tuple(map(_to_close, found.actions)), found.rule)

    def _named(self, wanted: str, rule: str) -> Understanding | None:
        """Look up one name, or several joined by "and"."""
        whole = self._lookup(_trim_name(wanted), rule)
        if whole is not None:
            return whole
        actions: list[Action] = []
        for name in wanted.split(" and "):
            found = self._lookup(_trim_name(name), rule)
            if found is None or found.status != "ok":
                return found
            actions += found.actions
        if len(actions) > _MAX_STEPS:
            return None
        return Understanding("ok", tuple(actions), rule)

    def _lookup(self, said: str, rule: str) -> Understanding | None:
        action = self._names.get(said)
        if action is not None:
            return Understanding("ok", (action,), rule)
        names = self._catalog.matches(said)
        if len(names) > 1:
            return Understanding("which", rule=rule, name=" or ".join(names))
        if names:
            return Understanding("ok", (self._installed_action(names[0]),), rule)
        return None

    @staticmethod
    def _installed_action(name: str) -> Action:
        return parse_action({"action": "open_app", "app": name})

    def _near_installed(self, said: str) -> Understanding | None:
        """A misheard or shortened installed app. Always asks: there are many names."""
        near = self._best(said, self._installed)
        if near is not None:
            return Understanding("ask", near.actions, near.rule)
        starts = self._catalog.starting_with(said)
        if len(starts) == 1:
            return Understanding(
                "ask", (self._installed_action(starts[0]),), f"starts with: {said}"
            )
        return self._sounds_like_name(said)

    def _sounds_like_name(self, said: str) -> Understanding | None:
        """Catch accents: "open bain" -> "Should I open Paint?". Always asks."""
        if len(said.split()) > 3:
            return None
        best: dict[str, tuple[float, Action]] = {}
        for name, action in {**self._installed, **self._names}.items():
            target = " ".join(action.args.values())
            score = sounds_like(said, name)
            if score > best.get(target, (0.0, action))[0]:
                best[target] = (score, action)
        ranked = sorted(best.values(), key=lambda item: item[0], reverse=True)
        if not ranked or ranked[0][0] < SOUND_SCORE:
            return None
        if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < _CLEAR_LEAD:
            return None  # Two names fit equally well.
        return Understanding("ask", (ranked[0][1],), f"sounds like: {said}")

    def _joined(self, text: str, *, close: bool) -> Understanding | None:
        """Split "A and B" only where both sides are commands on their own."""
        text = strip_leading_fillers(text)
        for join in _JOIN_RE.finditer(text):
            left_text, right_text = text[: join.start()], text[join.end() :]
            left = self._part(left_text, close=close)
            if left is None:
                continue
            opens = left.actions and left.actions[-1].kind in (
                ActionType.OPEN_APP,
                ActionType.SWITCH_APP,
            )
            if opens and (written := _THEN_WRITE_RE.match(right_text.strip())):
                right_text = f"type {written[1]}"
            right = self._part(right_text, close=close) or self._joined(
                right_text, close=close
            )
            if right is None:
                continue
            for part in (left, right):
                if part.status == "refused":
                    return part
            actions = left.actions + right.actions
            same_words = normalize(left_text) == normalize(right_text)
            if left.actions == right.actions and not same_words:
                # "Hide everything and show the desktop" is one wish in two ways. Running
                # it twice would undo it. "New tab and new tab" really means two.
                actions = left.actions
            if len(actions) > _MAX_STEPS:
                return Understanding("unknown", rule="too many steps")
            status = "ask" if "ask" in (left.status, right.status) else "ok"
            actions = _merge_site_search(actions)
            return Understanding(status, actions, f"{left.rule} + {right.rule}")
        return None

    def _part(self, text: str, *, close: bool) -> Understanding | None:
        norm = normalize(text)
        if not norm:
            return None
        result = self._exact(text, norm)
        if result is None and close and " " in _tidy(norm):
            # One word is too little to guess from inside a longer sentence.
            result = self._close(norm)
        if result is not None and result.status in ("ok", "ask", "refused"):
            return result
        return None

    def _close(self, norm: str) -> Understanding | None:
        """Near match by spelling. An unsure one gives way to a clear meaning."""
        spelled = self._spelled_like(norm)
        if spelled is None or spelled.status != "ask":
            return spelled
        if spelled.actions[0].kind in (
            ActionType.OPEN_APP,
            ActionType.CLOSE_APP,
            ActionType.SWITCH_APP,
        ):
            return spelled  # Probably a misheard name, which has no meaning to compare.
        if self._is_talk(norm):
            return None  # "What's the weather" is spelled like "what's the date".
        return self._by_meaning(norm) or spelled

    def _is_talk(self, norm: str) -> bool:
        """True when the meaning model is sure this is nothing Ultron can do."""
        if self._meaning is None:
            return False
        app, masked = self._mask_name(_tidy(norm))
        found = self._meaning.match(masked, named=app is not None)
        return found.talk >= _SURE_TALK and found.talk > found.score

    def _spelled_like(self, norm: str) -> Understanding | None:
        """Find a near match for a misheard phrase, or None if nothing is near."""
        if _NEVER_GUESS & set(norm.split()):
            return None
        norm = _tidy(norm)
        phrase = _canon(norm)
        switching = _SWITCH_RE.match(norm)
        if switching:
            near = self._near_installed(_trim_name(switching[1]))
            if near is not None and near.actions[0].kind is ActionType.OPEN_APP:
                return Understanding("ask", (_to_switch(near.actions[0]),), near.rule)
        opening = _OPEN_RE.match(norm) or _LOOSE_OPEN_RE.match(norm)
        if opening:
            # Compare names only. The shared word "open" would inflate every score.
            named = self._best(_trim_name(opening[opening.lastindex or 1]), self._names)
            if named is None and _OPEN_RE.match(norm):
                named = self._near_installed(_trim_name(opening[2]))
            if named is not None:
                return named
        found = self._best(phrase, self._phrases)
        closing = _CLOSE_RE.match(norm)
        if found is not None and found.rule.startswith("close to: close "):
            # "Close the door" shares only the verb with "close window", and "open the
            # window" shares only the object. Both must fit.
            target = found.rule.removeprefix("close to: close ")
            said = _trim_name(closing[1]) if closing else ""
            if _similar(said, target) < _CLOSE_TARGET_SCORE:
                found = None
        if found is None and closing:
            said = _trim_name(closing[1])
            named = self._best(said, self._names) or self._near_installed(said)
            if named is not None and named.actions[0].kind is ActionType.OPEN_APP:
                return Understanding("ask", (_to_close(named.actions[0]),), named.rule)
        return found or self._at_one_end(phrase)

    def _at_one_end(self, phrase: str) -> Understanding | None:
        """Catch "it's so noisy, turn it down" and "lock my computer, I'm leaving".

        Always asks, because a sentence that contains a command may be just talk.
        """
        words = phrase.split()
        if "and" in words or "then" in words:
            return None  # Two wishes. Doing only one of them would be wrong.
        if {"no", "not", "dont", "never", "without"} & set(words):
            return None  # "No need to take a screenshot".
        for size in range(len(words) - 1, 1, -1):
            for part in (" ".join(words[-size:]), " ".join(words[:size])):
                action = self._phrases.get(part)
                if action is not None and action.args.get("command") != "enter":
                    # Enter can send a message, so it is never offered as a guess.
                    return Understanding("ask", (action,), f"contains: {part}")
        return None

    @staticmethod
    def _best(phrase: str, choices: Mapping[str, Action]) -> Understanding | None:
        size = len(phrase.split())
        ranked: list[tuple[float, str, Action]] = []
        for known, action in choices.items():
            if abs(len(known.split()) - size) <= 1:
                ranked.append((_similar(phrase, known), known, action))
        if not ranked:
            return None
        ranked.sort(key=lambda item: item[0], reverse=True)
        score, known, action = ranked[0]
        if score < ASK_SCORE:
            return None
        rival = next((item[0] for item in ranked if item[2] != action), 0.0)
        clear = score >= RUN_SCORE and score - rival >= _CLEAR_LEAD
        status = "ok" if clear and not is_risky(action) else "ask"
        return Understanding(status, (action,), f"close to: {known}")

    def _by_meaning(self, norm: str) -> Understanding | None:
        """Last try: compare meanings. Anything that acts comes back as a question."""
        said = _tidy(norm)
        words = said.split()
        if (
            self._meaning is None
            or not 2 <= len(words) <= _MEANING_MAX_WORDS
            or _AND_RE.search(said)  # Never answer half of a question in silence.
            or (_NEGATIVE | _NEVER_GUESS) & set(words)
        ):
            return None
        app, masked = self._mask_name(said)
        found = self._meaning.match(
            masked, named=app is not None, skip=_CLOSE_WINDOW if app else ""
        )
        if (
            found.score < MEANING_SCORE
            or found.score - found.talk < _MEANING_OVER_TALK
            or found.score - found.rival < _MEANING_OVER_RIVAL
        ):
            return None
        rule = f"means: {found.example}"
        if found.label not in (OPEN, CLOSE):
            action = parse_action(found.label)
            harmless = action.kind in (ActionType.TELL, ActionType.HELP)
            return Understanding("ok" if harmless else "ask", (action,), rule)
        if app is None:
            return None
        if found.label == CLOSE:
            if app.kind is ActionType.OPEN_SITE:
                return Understanding("close_site", rule=rule)
            app = _to_close(app)
        return Understanding("ask", (app,), rule)

    def _meaning_joined(self, text: str) -> Understanding | None:
        """Two commands joined by "and", where one of them needs the meaning model."""
        text = strip_leading_fillers(text)
        for join in _JOIN_RE.finditer(text):
            if not _AND_RE.search(join[0]):
                continue  # "I'm done with Brave. Get rid of it." is one wish.
            parts = []
            for piece in (text[: join.start()], text[join.end() :]):
                part = self._part(piece, close=True) or self._by_meaning(
                    normalize(piece)
                )
                if part is None or part.status not in ("ok", "ask"):
                    break
                parts.append(part)
            if len(parts) == 2:
                left, right = parts
                actions = left.actions + right.actions
                if len(actions) <= _MAX_STEPS:
                    unsure = "ask" in (left.status, right.status)
                    status = "ask" if unsure else "ok"
                    return Understanding(status, actions, f"{left.rule} + {right.rule}")
        return None

    def _one_clause(self, text: str) -> Understanding | None:
        """Catch a command with a reason: "bring up Paint, I want to draw". Asks."""
        clauses = [
            c for c in _CLAUSE_RE.split(strip_leading_fillers(text)) if c.strip()
        ]
        if len(clauses) != 2:
            return None
        found = [self._part(clause, close=False) for clause in clauses]
        if (found[0] is None) == (found[1] is None):
            return None
        command = found[0] or found[1]
        other = normalize(clauses[1] if found[0] else clauses[0]).split()
        if command is None or command.status == "refused":
            return command
        if (len(other) <= 3 and _NEGATIVE & set(other)) or other[:1] in (
            ["no"],
            ["wait"],
        ):
            return Understanding("refused", rule="taken back")
        return Understanding("ask", command.actions, f"{command.rule}, with a reason")

    def _bare_name(self, norm: str) -> Understanding | None:
        """Only a name, as in "Obsidian please"."""
        action = {**self._installed, **self._names}.get(_tidy(norm))
        return Understanding("ask", (action,), "just a name") if action else None

    def _mask_name(self, said: str) -> tuple[Action | None, str]:
        """Swap one known app or site name for "the app", so all apps look alike."""
        padded = f" {said} "
        names = {**self._installed, **self._names}
        inside = [name for name in names if len(name) > 3 and f" {name} " in padded]
        if not inside:
            return None, said
        name = max(inside, key=len)
        rest = padded.replace(f" {name} ", " the app ", 1)
        if any(f" {other} " in rest for other in inside):
            return None, said  # Two apps in one sentence: too easy to mix up.
        return names[name], " ".join(rest.split()).replace("the the app", "the app")

    def _explain(self, norm: str) -> Understanding:
        """Say why nothing matched, when the reason is clear."""
        norm = _tidy(norm)
        if _TIMER_START_RE.match(norm):
            return Understanding("unclear_time", rule="timer <time>")
        opening = _OPEN_RE.match(norm)
        if opening and opening[1] in ("open", "open up", "launch"):
            name = _trim_name(opening[2])
            if len(name.split()) <= 2:
                return Understanding("unknown_name", rule="open <name>", name=name)
        closing = _CLOSE_RE.match(norm)
        if closing and norm.startswith(("close ", "quit ")):
            name = _trim_name(closing[1])
            if len(name.split()) <= 2:
                return Understanding("unknown_name", rule="close <name>", name=name)
        return Understanding("unknown")


def _to_switch(action: Action) -> Action:
    return parse_action({"action": "switch_app", "app": action.args["app"]})


def _to_close(action: Action) -> Action:
    return parse_action({"action": "close_app", "app": action.args["app"]})


_CLOSE_WINDOW = json.dumps({"action": "window", "command": "close"}, sort_keys=True)


def meaning_phrases() -> list[tuple[str, str]]:
    """The fixed phrases as examples, without the ones too risky to reach by meaning."""
    return [
        (json.dumps(payload, sort_keys=True), phrase)
        for payload, phrases in _PHRASES
        if payload["action"] != "exit" and payload.get("command") != "enter"
        for phrase in phrases
    ]


def _trim_name(name: str) -> str:
    match = _NAME_TRIM_RE.match(name.strip())
    return match[1] if match else name
