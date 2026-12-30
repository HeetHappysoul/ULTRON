"""The conversation: understand a sentence, act on it, and choose the reply.

There is no microphone, keyboard or speaker in this file, so every conversation can
be tested as plain text.
"""

import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from ultron.actions import ASSISTANT_KINDS, Action, ActionType, parse_action
from ultron.apps import AppCatalog, without_brackets
from ultron.config import Config
from ultron.durations import say_duration
from ultron.executor import SAVE_BUTTONS, Executor
from ultron.meaning import MeaningMatcher
from ultron.router import normalize
from ultron.targets import MAX_NUMBERS, chosen_number
from ultron.timers import Timer, TimerBoard
from ultron.understand import Understander, Understanding, is_risky, parse_answer
from ultron.wake import CALLED, MAYBE_CALLED, after_wake_word, hidden_calls

_DISPLAY_NAMES = {
    "vscode": "VS Code",
    "explorer": "File Explorer",
    "youtube": "YouTube",
    "github": "GitHub",
}

# You can see or hear these happen, so speaking as well would only get in the way.
_QUIET_KINDS = frozenset(
    {
        ActionType.VOLUME,
        ActionType.MEDIA,
        ActionType.SCROLL,
        ActionType.EDIT,
        ActionType.WINDOW,
        ActionType.TYPE_TEXT,
        ActionType.SWITCH_APP,
        ActionType.TYPE_IN_BOX,
        ActionType.NEW_TAB,
        ActionType.CLOSE_TAB,
        ActionType.CLICK,
        ActionType.NUMBERS,
        ActionType.NAVIGATE,
        ActionType.ZOOM,
        ActionType.PRESS_KEY,
    }
)

# After one of these, a waiting question is asked again instead of dropped.
_NOT_UNDERSTOOD = frozenset({"unknown", "unknown_name", "empty", "unclear_time"})
_MAX_RETRIES = 2

_COMMAND_WORDS = (
    "Open",
    "Close",
    "Search",
    "Type",
    "tab",
    "window",
    "volume",
    "mute",
    "screenshot",
    "timer",
    "song",
    "Settings",
    "Camera",
)

_FAILURES = {
    "window is frozen": "That window has stopped responding, so I can't use it right now.",
    "clicking in a terminal is blocked": "I don't click inside terminals or the Run box.",
    "screen changed": "The screen changed, so I didn't click. Please ask me again.",
    "something is in the way": "Something is covering it, so I didn't click.",
    "no such number": "There's no such number on the screen.",
    "numbers need the bar": "I can only show numbers in live mode with the bar on.",
    "no browser in focus": "Click on your browser first, then ask me again.",
    "no window in focus": "There's no window in front to do that in.",
    "typing into a terminal is blocked": (
        "I don't type into terminals or the Run box, because the text could run as a command."
    ),
    "closing a terminal is blocked": (
        "I don't close terminals. I might be running in that one."
    ),
    "password box": "I don't type into password boxes. Please do that one yourself.",
    "box not ready": "I found the box, but couldn't put the cursor in it.",
    "window changed": "Another window came to the front, so I stopped typing.",
    "text not confirmed": "I typed it, but it doesn't look right. Please check it.",
    "app is behind": "It's open, but behind another window.",
    "app is not open": "It isn't open.",
    "app is still open": (
        "I asked it to close, but it's still open. It may be waiting for you to save."
    ),
}

HELP_TEXT = (
    "You can ask me to open an app or a website, search the web or YouTube, type for "
    "you, click things on the screen by name, show numbers to click, go back, zoom, "
    "change the volume, control music, scroll, manage windows and tabs, take a screenshot, "
    "set a timer, or tell you the time, date or battery."
)

Battery = tuple[int, bool]


@dataclass(frozen=True)
class Reply:
    """What to tell the user after one utterance."""

    text: str
    status: str
    speak: bool = True
    actions: tuple[Action, ...] = ()
    end: bool = False


def read_battery() -> Battery | None:
    """Return (percent, plugged in), or None on a PC without a battery."""
    if sys.platform != "win32":
        return None
    import win32api

    power = win32api.GetSystemPowerStatus()
    percent = int(power["BatteryLifePercent"])
    return (percent, power["ACLineStatus"] == 1) if 0 <= percent <= 100 else None


def display_name(name: str) -> str:
    """Name of an app or site as it should be read out."""
    if name in _DISPLAY_NAMES:
        return _DISPLAY_NAMES[name]
    # Start menu names already have their own capitals, such as "MySQL Workbench".
    return name.title() if name.islower() else name


def key_terms(config: Config) -> list[str]:
    """Names the speech model should expect to hear.

    Only the names in config.toml. Adding every installed app was tried and made other
    sentences worse.
    """
    names = [display_name(name) for name in (*config.apps, *config.sites)]
    return list(dict.fromkeys(["Ultron", *names, *config.stt.your_words]))


def second_terms(config: Config) -> list[str]:
    """Words to expect on the second listen, when the first one made no sense."""
    return list(dict.fromkeys([*key_terms(config), *_COMMAND_WORDS]))


def describe(action: Action) -> str:
    """Describe an action so it fits after "I would" or "Should I"."""
    args = action.args
    match action.kind:
        case ActionType.OPEN_APP:
            return f"open {display_name(args['app'])}"
        case ActionType.SWITCH_APP:
            return f"switch to {display_name(args['app'])}"
        case ActionType.CLOSE_APP:
            return f"close {display_name(args['app'])}"
        case ActionType.OPEN_SITE:
            return f"open {display_name(args['site'])}"
        case ActionType.SEARCH_YOUTUBE:
            return f"search YouTube for {args['query']}"
        case ActionType.WEB_SEARCH:
            place = "" if "scope" in args else "the web "
            return f"search {place}for {args['query']}"
        case ActionType.TYPE_TEXT:
            place = f" in {display_name(args['app'])}" if "app" in args else ""
            return f"type{place}: {args['text']}"
        case ActionType.TYPE_IN_BOX:
            box = f"{args['box']} box" if "box" in args else "text box"
            return f"type {args['text']} in the {box}"
        case ActionType.NEW_TAB:
            return "open a new tab"
        case ActionType.CLOSE_TAB:
            return "close this tab"
        case ActionType.VOLUME:
            if args["change"] == "mute":
                return "switch mute on or off"
            return f"turn the volume {args['change']}"
        case ActionType.MEDIA:
            return {
                "play_pause": "play or pause",
                "stop": "stop the music",
                "next": "skip to the next track",
                "previous": "go back a track",
            }[args["control"]]
        case ActionType.SCROLL:
            where = args["direction"]
            return f"scroll to the {where}" if where in ("top", "bottom") else f"scroll {where}"
        case ActionType.CLICK:
            verb = f"{args['how']} click" if "how" in args else "click"
            nth = f"number {args['nth']}: " if "nth" in args else ""
            name = re.sub(r"\bdont\b", "don't", args["target"])
            return f"{verb} {nth}{name}"
        case ActionType.NUMBERS:
            return f"{args['command']} numbers"
        case ActionType.NAVIGATE:
            return {
                "back": "go back",
                "forward": "go forward",
                "refresh": "refresh the page",
                "next_tab": "go to the next tab",
                "previous_tab": "go to the previous tab",
                "reopen_tab": "reopen the last tab",
            }[args["where"]]
        case ActionType.ZOOM:
            return "reset the zoom" if args["change"] == "reset" else f"zoom {args['change']}"
        case ActionType.PRESS_KEY:
            key = {"esc": "Escape", "space": "the space bar"}.get(
                args["key"], args["key"].title()
            )
            times = args.get("times", "1")
            return f"press {key}" if times == "1" else f"press {key} {times} times"
        case ActionType.WINDOW:
            return {
                "minimize": "minimize this window",
                "maximize": "maximize this window",
                "close": "close this window",
                "switch": "switch windows",
                "left": "move this window to the left half",
                "right": "move this window to the right half",
                "show_desktop": "show the desktop",
            }[args["command"]]
        case ActionType.EDIT:
            return {"select_all": "select everything", "enter": "press Enter"}.get(
                args["command"], args["command"]
            )
        case ActionType.SCREENSHOT:
            return "take a screenshot"
        case ActionType.LOCK_PC:
            return "lock the PC"
        case ActionType.SET_TIMER:
            return f"set a timer for {say_duration(int(args['seconds']))}"
        case ActionType.CANCEL_TIMER:
            return "cancel your timers"
        case ActionType.TELL:
            return f"tell you the {args['topic']}"
        case ActionType.HELP:
            return "list what I can do"
        case ActionType.REPEAT:
            return "repeat that"
        case ActionType.EXIT:
            return "stop listening"
    return "do nothing"


def _verb(action: Action) -> str:
    return f"{action.args['how']} click" if "how" in action.args else "click"


def _with_yes(action: Action) -> Action:
    return parse_action({"action": action.kind.value, **action.args, "sure": "yes"})


def _without_yes(action: Action) -> Action:
    if "sure" not in action.args:
        return action
    args = {name: value for name, value in action.args.items() if name != "sure"}
    return parse_action({"action": action.kind.value, **args})


_SAVE_LEAD_RE = re.compile(
    r"^(?:(?:yes|no|okay|ok|please|just|click|press|tap|select|choose|on|the) )+"
)
_SAVE_TAIL_RE = re.compile(r"(?: (?:button|please|it|them|the|my|file|changes|text))+$")
_SAVE_WORDS = {
    # Read only while the question is open, so "don't say" can only be "don't save".
    # A plain "don't" or "no" is not enough to lose text.
    "save": "save", "safe": "save", "same": "save",
    "dont save": "discard", "do not save": "discard", "dont say": "discard",
    "dont safe": "discard", "dont saved": "discard", "discard": "discard",
    "cancel": "cancel", "never mind": "cancel", "nevermind": "cancel", "leave": "cancel",
    "leave it": "cancel", "leave it open": "cancel", "keep it open": "cancel",
}
_SAVE_ANSWER_S = 20.0  # There is more to read than in a yes or no question.


def read_save_answer(text: str) -> str:
    """"save", "discard", "cancel", or "" if it is something else."""
    said = normalize(text)
    if said in _SAVE_WORDS:
        return _SAVE_WORDS[said]
    said = _SAVE_TAIL_RE.sub("", _SAVE_LEAD_RE.sub("", said))
    return _SAVE_WORDS.get(said, "")


def _click_number(text: str) -> Action:
    return parse_action({"action": "click", "target": str(chosen_number(text))})


def _finished_text(action: Action) -> str:
    match action.kind:
        case ActionType.OPEN_APP:
            return f"{display_name(action.args['app'])} is open."
        case ActionType.CLOSE_APP:
            return f"{display_name(action.args['app'])} is closed."
        case ActionType.OPEN_SITE:
            return f"Opening {display_name(action.args['site'])}."
        case ActionType.SEARCH_YOUTUBE | ActionType.WEB_SEARCH:
            return f"Here are the results for {action.args['query']}."
        case ActionType.TYPE_TEXT | ActionType.TYPE_IN_BOX:
            return f"Typed{describe(action).removeprefix('type')}."
        case ActionType.CLICK:
            return f"{describe(action).capitalize().replace('click', 'clicked', 1)}.".replace(
                "Click ", "Clicked ", 1
            )
        case ActionType.SCREENSHOT:
            return "Screenshot taken."
        case ActionType.LOCK_PC:
            return "Locking the PC."
    return f"Done: {describe(action)}."


class Assistant:
    """Holds one conversation, including a question waiting for a yes or no."""

    def __init__(
        self,
        config: Config,
        executor: Executor,
        *,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = datetime.now,
        battery: Callable[[], Battery | None] = read_battery,
        catalog: AppCatalog | None = None,
        meaning: MeaningMatcher | None = None,
    ) -> None:
        self._executor = executor
        self._understander = Understander.from_config(config, catalog, meaning)
        self._answer_timeout = config.assistant.answer_timeout_s
        self._clock = clock
        self._now = now
        self._battery = battery
        self.timers = TimerBoard(clock)
        self._pending: tuple[Action, ...] = ()
        self._saving: tuple[Action, ...] = ()  # Closing this app raised a save question.
        self._save_question = ""
        self._listen_until = 0.0
        self._last_text = ""
        self.meant_for_me = ""  # Hands-free: the part of the last sentence after the name.
        self._retries = 0
        self._careful = False

    @property
    def expecting(self) -> bool:
        """True while a reply is welcome without the wake word."""
        return self._clock() < self._listen_until

    def makes_sense(self, text: str, *, ambient: bool = False) -> bool:
        """False when listening to the recording again could help.

        A waiting yes/no question always counts as making sense: expecting certain words
        could turn noise into a "yes".
        """
        if self.expecting and (self._pending or self._saving):
            return True
        if self._executor.choosing and chosen_number(text) is not None:
            return True
        command = after_wake_word(text) if ambient else text
        if command is None:
            # Not for Ultron, unless something like the name comes before a command.
            if self._hidden_command(text, CALLED):
                return True
            named = any(score == 1.0 for score, _rest in hidden_calls(text))
            return not named and not self._hidden_command(text, MAYBE_CALLED)
        if ambient and not command:
            return True
        return self._understander.understand(command).status not in _NOT_UNDERSTOOD

    def is_called(self, text: str) -> bool:
        """True if hands-free speech is meant for Ultron."""
        if self.expecting or after_wake_word(text) is not None:
            return True
        if self._executor.choosing and chosen_number(text) is not None:
            return True
        return bool(self._hidden_command(text, CALLED))

    def handle(self, text: str, *, unsure: bool = False, ambient: bool = False) -> Reply:
        """Handle one utterance and remember the reply for "say that again".

        unsure: the words came from a second listen, so risky actions ask first.
        ambient: hands-free, where anybody in the room may have spoken.
        """
        self._careful = unsure or ambient
        reply = self._handle(text, unsure=unsure)
        if reply.text:
            self._last_text = reply.text
        return reply

    def handle_ambient(self, text: str, *, unsure: bool = False) -> Reply | None:
        """Handle hands-free speech. None means it was not meant for Ultron."""
        self.meant_for_me = text
        command = after_wake_word(text)
        numbered = self._executor.choosing and chosen_number(text) is not None
        if command is None and (self.expecting or numbered):
            command = text
        elif command is None:
            command = self._hidden_command(text, CALLED)
            if not command:
                return None
            unsure = True
            self.meant_for_me = command
        elif not command:
            self._listen_until = self._clock() + self._answer_timeout
            return Reply("Yes?", "listening")
        return self.handle(command, unsure=unsure, ambient=True)

    def _hidden_command(self, text: str, sure: float) -> str:
        """The command after a name that was misheard or came late, or ''."""
        for score, rest in hidden_calls(text):
            if score >= sure and self._understander.understand(rest).actions:
                return rest
        return ""

    def look_ahead(self) -> None:
        """The user has started talking: get ready."""
        self._executor.look_ahead()

    def put_away(self) -> None:
        """Esc: take the numbers off the screen."""
        self._executor.forget_numbers()

    def announcements(self) -> list[str]:
        """Text for every timer that has just finished."""
        return [self._timer_done(timer) for timer in self.timers.pop_finished()]

    def _handle(self, text: str, *, unsure: bool = False) -> Reply:
        pending = self._pending if self.expecting else ()
        saving = self._saving if self.expecting else ()
        retries = self._retries
        self._pending = self._saving = ()
        self._listen_until = 0.0
        if saving and (answer := read_save_answer(text)):
            self._retries = 0
            return self._answer_save(answer, saving)
        meant = self._understander.understand(text)
        if saving and retries < _MAX_RETRIES and (
            meant.status in _NOT_UNDERSTOOD
            or meant.status == "refused"
            or parse_answer(text) is not None
        ):
            self._retries = retries + 1  # A plain "yes" does not say which button.
            return self._ask_to_save(saving, "Sorry, which one? ")
        if pending:
            answer = self._read_answer(text, pending, meant)
            if answer is True:
                return self._run(pending)
            if answer is False:
                return Reply("Okay, I won't.", "declined")
            if meant.status in _NOT_UNDERSTOOD and retries < _MAX_RETRIES:
                # One misheard "yes" must not throw the question away.
                self._retries = retries + 1
                return self._ask(pending, "Sorry, I didn't catch that. ")
        self._retries = 0
        if self._executor.choosing and chosen_number(text) is not None:
            return self._run((_click_number(text),))
        match meant.status:
            case "ok" if unsure and any(
                # For Enter the executor asks: it can say where Enter would go.
                is_risky(action) and action.args.get("command") != "enter"
                for action in meant.actions
            ):
                return self._ask(meant.actions)
            case "ok":
                return self._run(meant.actions)
            case "ask":
                return self._ask(meant.actions)
            case "which":
                names = meant.name.split(" or ")
                short = [without_brackets(name) for name in names]
                if len(set(short)) == len(names):
                    names = short
                return Reply(
                    f"I found {' and '.join(names)}. Say which one, for example: "
                    f"open {names[0]}.",
                    "which",
                )
            case "close_site":
                return Reply(
                    "That's a website. Go to its tab and say: close this tab.",
                    "close_site",
                )
            case "refused":
                return Reply("Okay, I won't do anything.", "refused", speak=False)
            case "empty":
                return Reply("I didn't hear a command.", "empty", speak=False)
            case "unknown_name":
                return Reply(
                    f"I heard {meant.name}, but I can't find an app like that on this PC.",
                    "unknown_name",
                )
            case "unclear_time":
                return Reply(
                    "For how long? Say something like: set a timer for five minutes.",
                    "unclear_time",
                )
        return Reply("Sorry, I don't know that one. Say help for ideas.", "unknown")

    def _ask(self, actions: tuple[Action, ...], start: str = "") -> Reply:
        """Ask before acting, and keep the actions until the answer comes."""
        question = self._question(actions)
        if "?" not in question:
            return Reply(question, "not_open")
        self._pending = actions
        self._listen_until = self._clock() + self._answer_timeout
        return Reply(start + question, "ask", actions=actions)

    def _ask_to_save(self, closing: tuple[Action, ...], start: str = "") -> Reply:
        """An app asked about unsaved work. Only the user can answer that."""
        self._saving = closing
        self._listen_until = self._clock() + _SAVE_ANSWER_S
        return Reply(f"{start}{self._save_question}", "save", actions=closing)

    def _answer_save(self, answer: str, closing: tuple[Action, ...]) -> Reply:
        """Press the button the user chose, then go on closing the app."""
        name = display_name(closing[0].args["app"])
        status, detail = self._executor.answer_save(answer)
        if status != "done":
            return Reply(self._failure_text(closing[0], status, detail), status)
        if answer == "cancel":
            return Reply(f"Okay, {name} stays open.", "declined")
        if answer == "save" and detail == "open":
            return Reply("I pressed Save. If it wants a file name, please type one.", "done")
        if self._executor.window_count(closing[0].args["app"]) == 0:
            rest = self._run(closing[1:]) if len(closing) > 1 else None
            closed = f"{name} is closed."
            return replace(rest, text=f"{closed} {rest.text}") if rest else Reply(closed, "done")
        return self._run(closing)

    @staticmethod
    def _read_answer(
        text: str, pending: tuple[Action, ...], meant: Understanding
    ) -> bool | None:
        """Yes, no or neither. Asking for the same thing again also means yes."""
        if meant.actions == tuple(_without_yes(action) for action in pending):
            return True
        if meant.status == "refused":
            return False
        verb = describe(pending[0]).split()[0]
        said = text.lower().strip(" .!?")
        if said in (f"{verb} it", f"{verb} it please", f"please {verb} it"):
            return True
        return parse_answer(text)

    def _question(self, actions: tuple[Action, ...]) -> str:
        """Ask before acting, or say so at once if there is nothing to close."""
        question = f"Should I {' and '.join(describe(action) for action in actions)}?"
        if len(actions) == 1 and actions[0].kind is ActionType.CLOSE_APP:
            name = actions[0].args["app"]
            count = self._executor.window_count(name)
            if count == 0:
                return f"{display_name(name)} isn't open."
            if count is not None and count > 1:
                question += f" It has {count} windows."
        return question

    def _run(self, actions: tuple[Action, ...]) -> Reply:
        """Run steps in order and stop at the first one that fails."""
        said: list[str] = []
        planned: list[str] = []
        speak = False
        status = "done"
        for index, action in enumerate(actions):
            if action.kind in ASSISTANT_KINDS:
                said.append(self._answer(action))
                speak = True
                continue
            result = self._executor.execute(action, careful=self._careful)
            if result.status == "confirm":
                self._pending = (_with_yes(action), *actions[index + 1 :])
                self._listen_until = self._clock() + self._answer_timeout
                name = result.detail
                if action.kind is not ActionType.CLICK:
                    question = f"Should I {describe(action)} {name}".rstrip() + "?"
                elif name:
                    question = f"Should I {_verb(action)} {name}?"
                else:
                    question = "That one has no name. Should I click it?"
                if normalize(name) in SAVE_BUTTONS["discard"]:
                    question += " What isn't saved will be lost."
                return Reply(" ".join([*said, question]), "ask", actions=self._pending)
            if result.status == "choose":
                first = f" These are the first {MAX_NUMBERS}." if result.detail == str(MAX_NUMBERS) else ""
                said.append(f"Say the number you want.{first}")
                return Reply(" ".join(said), "choose", actions=actions)
            if result.status == "dry_run":
                planned.append(describe(action))
                status, speak = "dry_run", True
            elif result.status == "done":
                said.append(_finished_text(action))
                speak = speak or action.kind not in _QUIET_KINDS
            elif result.detail.startswith("asks to save: "):
                name = display_name(action.args["app"])
                file = result.detail.removeprefix("asks to save: ")
                about = f" about \u201c{file}\u201d" if file and file != name else ""
                self._save_question = (
                    f"{name} is asking{about}. Say save, don't save, or cancel."
                )
                return self._ask_to_save(actions[index:], "".join(f"{x} " for x in said))
            else:
                said.append(self._failure_text(action, result.status, result.detail))
                status, speak = result.status, True
                break
        if planned:
            said.insert(0, f"Practice mode. I would {' and '.join(planned)}.")
        ended = any(action.kind is ActionType.EXIT for action in actions)
        return Reply(" ".join(said), status, speak, actions, end=ended)

    @staticmethod
    def _failure_text(action: Action, status: str, detail: str) -> str:
        if status == "cancelled":
            return "Stopped."
        if detail == "focus timeout" and action.kind is ActionType.OPEN_APP:
            name = display_name(action.args["app"])
            return f"I started {name}, but it didn't come to the front."
        if detail == "nothing to click":
            if action.kind is ActionType.NUMBERS:
                return "I can't see anything to click in this window."
            return (
                f"I can't find {action.args['target']} on the screen. "
                "Say show numbers to see what I can click."
            )
        if detail.startswith("will not click: "):
            name = detail.removeprefix("will not click: ")
            return f"I don't delete, pay or trade. Please click {name} yourself."
        if detail.startswith("several things: "):
            return f"I found more than one: {detail.partition(': ')[2]}. Say the full name."
        if detail == "no such box":
            box = (
                f"a {action.args['box']} box" if "box" in action.args else "a text box"
            )
            return f"I can't find {box} in this window, so I didn't type anything."
        if detail.startswith("several boxes"):
            names = detail.partition(": ")[2]
            found = (
                f"I found more than one: {names}."
                if names
                else "I found several boxes."
            )
            return f"{found} Say which one, or click it first and say: type, then your words."
        return _FAILURES.get(detail, f"That didn't work: {detail}.")

    def _answer(self, action: Action) -> str:
        match action.kind:
            case ActionType.TELL:
                return self._tell(action.args["topic"])
            case ActionType.SET_TIMER:
                seconds = int(action.args["seconds"])
                label = action.args.get("label", "")
                if not self.timers.add(seconds, label):
                    return "You already have ten timers running."
                if label:
                    return f"I'll remind you to {label} in {say_duration(seconds)}."
                return f"Timer set for {say_duration(seconds)}."
            case ActionType.CANCEL_TIMER:
                count = self.timers.clear()
                if not count:
                    return "No timers are running."
                return (
                    "Timer cancelled." if count == 1 else f"{count} timers cancelled."
                )
            case ActionType.HELP:
                return HELP_TEXT
            case ActionType.REPEAT:
                return self._last_text or "I haven't said anything yet."
            case ActionType.EXIT:
                return "Goodbye."
        return ""

    def _tell(self, topic: str) -> str:
        now = self._now()
        if topic == "time":
            return f"It's {now.strftime('%I:%M %p').lstrip('0')}."
        if topic == "date":
            return f"It's {now:%A}, {now.day} {now:%B %Y}."
        if topic == "timer":
            running = self.timers.remaining()
            if not running:
                return "No timers are running."
            return f"{say_duration(running[0][1])} left.".capitalize()
        battery = self._battery()
        if battery is None:
            return "I can't read a battery on this PC."
        percent, plugged_in = battery
        return f"Battery is at {percent} percent{', plugged in' if plugged_in else ''}."

    @staticmethod
    def _timer_done(timer: Timer) -> str:
        if timer.label:
            return f"Reminder: {timer.label}."
        return f"Time's up. Your timer for {say_duration(timer.seconds)} is done."
