"""The apps installed on this PC, and how people say their names.

Speech never becomes a path or a command. It can only pick an entry that Windows
itself lists in the Start menu.
"""

import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass

from ultron.router import normalize

_MAX_NAME = 64
_MARKS_RE = re.compile(r"[®™©\ufffd]")
_BRACKETS_RE = re.compile(r"\s*\([^)]*\)")
_MAKERS = ("microsoft ", "windows ", "google ", "nvidia ", "intel ")
_VERSION_RE = re.compile(r"(?: \d+)+$")
# Start menu entries that change the PC as soon as they are opened.
_CHANGES_PC_RE = re.compile(
    r"\b(?:un)?install(?:er)?\b|\bremove\b|\brepair\b|\bsetup\b|\breset\b",
    re.IGNORECASE,
)
_NOT_AN_APP_RE = re.compile(r"^[a-z]+://|\.(?:html?|url|pdf|txt|chm)$", re.IGNORECASE)


@dataclass(frozen=True)
class InstalledApp:
    """One Start menu entry. app_id is the ID Windows uses to launch it."""

    name: str
    app_id: str


@dataclass(frozen=True)
class WindowInfo:
    """What Windows says about one open window."""

    handle: int
    exe_path: str = ""
    window_class: str = ""
    window_id: str = ""  # app ID set on the window itself
    process_id: str = ""  # app ID of a packaged (Store) app's process
    description: str = ""  # "Google Chrome", from the program file

    @property
    def process(self) -> str:
        """Lowercase program name, e.g. "chrome.exe"."""
        return self.exe_path.replace("/", "\\").rsplit("\\", 1)[-1].lower()


_DESKTOP_CLASSES = frozenset(
    {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
)
_FOLDER_CLASSES = frozenset({"CabinetWClass", "ExploreWClass"})
_EXPLORER_ID = "microsoft.windows.explorer"


def owns_window(app: InstalledApp, window: WindowInfo) -> bool:
    """Decide if a window belongs to an app. Titles are never used: anyone can set them."""
    if window.window_class in _DESKTOP_CLASSES:
        return False  # Same program as File Explorer, but closing it hits the desktop.
    app_id = app.app_id.lower()
    is_folder = window.window_class in _FOLDER_CLASSES
    if is_folder or app_id == _EXPLORER_ID:
        return is_folder and app_id == _EXPLORER_ID

    window_id = window.window_id.lower()
    if window_id:
        # Browsers may add a profile. A web app installed from Chrome has another ID.
        return window_id == app_id or window_id.startswith(app_id + ".userdata.")
    if window.process_id:
        return window.process_id.lower() == app_id

    exe = window.exe_path.lower()
    if app_id.endswith(".exe"):
        tail = app_id.split("}\\", 1)[-1]
        return exe == app_id or exe.endswith("\\" + tail)
    stem = window.process.removesuffix(".exe")
    name = spoken(app.name)
    return bool(name) and name in (spoken(window.description), spoken(stem))


def spoken(name: str) -> str:
    """Normalize an app name the way a spoken name is normalized."""
    return normalize(_MARKS_RE.sub("", name).replace("&", " and "))


def is_openable(app: InstalledApp) -> bool:
    """Leave out installers, web links and documents."""
    return bool(
        app.app_id
        and 0 < len(app.name) <= _MAX_NAME
        and app.name.isprintable()
        and spoken(app.name)
        and not _CHANGES_PC_RE.search(app.name)
        and not _NOT_AN_APP_RE.search(app.app_id)
    )


def without_brackets(name: str) -> str:
    """Drop "(64-bit)" and similar, which nobody says aloud."""
    return _BRACKETS_RE.sub("", name).strip()


def _short_names(name: str) -> tuple[set[str], set[str]]:
    """Shorter ways to say a name: one thing dropped, then several."""
    full = spoken(name)
    plain = spoken(without_brackets(name))

    def _without_maker(text: str) -> str:
        for maker in _MAKERS:
            if text.startswith(maker):
                return text[len(maker) :]
        return text

    one = {plain, _without_maker(full)} - {full}
    several = {_without_maker(plain), _VERSION_RE.sub("", plain)} - one - {full}
    return one, {short for short in several if short}


class AppCatalog:
    """Finds an installed app by its spoken name."""

    def __init__(self, apps: Iterable[InstalledApp] = ()) -> None:
        usable = [app for app in apps if is_openable(app)]
        self._by_name = {app.name: app for app in usable}
        # Tiers in order of trust: full name, one part dropped, several dropped.
        self._tiers: tuple[dict[str, set[str]], ...] = ({}, {}, {})
        for app in self._by_name.values():
            for tier, names in zip(
                self._tiers, ({spoken(app.name)}, *_short_names(app.name)), strict=True
            ):
                for short in names:
                    tier.setdefault(short, set()).add(app.name)

    def __len__(self) -> int:
        return len(self._by_name)

    def get(self, name: str) -> InstalledApp | None:
        """Look up an app by the exact name Windows gives it."""
        return self._by_name.get(name)

    def matches(self, said: str) -> tuple[str, ...]:
        """Names that fit exactly. More than one means the user must choose."""
        for tier in self._tiers:
            if said in tier:
                return tuple(sorted(tier[said]))
        return ()

    def starting_with(self, said: str) -> tuple[str, ...]:
        """Names that begin with these words: "epic games" -> Epic Games Launcher."""
        if len(said) < 4:
            return ()
        return tuple(
            sorted(n for n in self._by_name if spoken(n).startswith(said + " "))
        )

    def spoken_names(self) -> dict[str, str]:
        """Every unambiguous way to say each app, for matching misheard names."""
        found: dict[str, str] = {}
        for tier in self._tiers:
            for said, names in tier.items():
                if len(names) == 1:
                    found.setdefault(said, next(iter(names)))
        return found


def load_catalog() -> AppCatalog:
    """Read the Start menu list from Windows. Empty on other systems."""
    if sys.platform != "win32":
        return AppCatalog()
    import pythoncom
    import win32com.client

    # Only the first thread to load pythoncom is set up automatically.
    pythoncom.CoInitialize()
    folder = win32com.client.Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
    if folder is None:
        return AppCatalog()
    return AppCatalog(InstalledApp(str(i.Name), str(i.Path)) for i in folder.Items())
