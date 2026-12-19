"""Control the computer R.U.B.A.I runs on: apps, media keys, windows, files,
keyboard and shell commands.

The pc_* skills (skills/pc.py) are thin wrappers around these functions.
Windows is the main target (it is what the project's author uses); macOS and
Linux get the parts that have a simple equivalent, and a clear error for the
rest. Everything uses the standard library (ctypes for the Windows API), so
nothing new has to be installed.

What runs without asking and what needs the user's "yes" is decided by the
skills (confirm=True), not here. Two guards live here because they protect
every caller:
- secret files (SSH keys, .env files, R.U.B.A.I's own secrets, browser
  password stores...) are never read or listed;
- opening a program or script by its path goes through pc_run instead of
  pc_open, so it always needs a yes.
"""

from __future__ import annotations

import ctypes
import difflib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import webbrowser
from dataclasses import dataclass
from pathlib import Path

SYSTEM = platform.system()  # "Windows", "Darwin" or "Linux"

# Longest text handed back to the AI (it is re-read at every step).
MAX_OUTPUT = 4000
MAX_FILE_CHARS = 8000
COMMAND_TIMEOUT = 60


class PCError(Exception):
    """A readable error for the AI (and the user)."""


# --------------------------------------------------------------- utilities
def normalize(text: str) -> str:
    """Lower case, no accents, single spaces: 'Téléchargements' -> 'telechargements'."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text).strip().lower()


def _cap(text: str, limit: int = MAX_OUTPUT) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n[... {len(text) - limit} more characters cut]"


# --------------------------------------------------------------- secrets
# Never read, list or open these, whoever asks: a page or a mail read by the
# AI could try to make it leak them.
SECRET_DIRS = {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker"}
SECRET_NAMES = {
    ".env", "secrets.json", "spotify.json", "credentials.json", ".netrc",
    "_netrc", ".git-credentials", "login data", "cookies", "web data",
    "key4.db", "logins.json", "cert9.db", ".pypirc", ".npmrc",
}  # fmt: skip
SECRET_SUFFIXES = (".pem", ".key", ".pfx", ".p12", ".kdbx", ".ppk")


def is_secret(path: Path) -> bool:
    parts = [p.lower() for p in path.parts]
    if any(p in SECRET_DIRS for p in parts):
        return True
    name = path.name.lower()
    if name in SECRET_NAMES or name.startswith(".env."):
        return True
    if name.startswith("id_") and not name.endswith(".pub"):
        return True  # id_rsa, id_ed25519...
    return name.endswith(SECRET_SUFFIXES)


# --------------------------------------------------------------- launching
# Files that run code when opened: they go through pc_run (needs a yes).
RUNNABLE = {
    ".exe", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".vbe", ".js", ".jse",
    ".wsf", ".wsh", ".msi", ".msp", ".scr", ".hta", ".cpl", ".jar", ".py",
    ".pyw", ".sh", ".reg", ".app", ".command", ".lnk", ".url",
}  # fmt: skip

# Folders the user names by voice, in English and French.
FOLDERS = {
    "home": "", "accueil": "", "dossier personnel": "",
    "desktop": "Desktop", "bureau": "Desktop",
    "downloads": "Downloads", "telechargements": "Downloads",
    "documents": "Documents", "mes documents": "Documents",
    "pictures": "Pictures", "images": "Pictures", "photos": "Pictures",
    "music": "Music", "musique": "Music",
    "videos": "Videos", "video": "Videos",
}  # fmt: skip

# Apps opened through a link (URI): they work whatever way they were installed.
WINDOWS_URIS = {
    "settings": "ms-settings:", "parametres": "ms-settings:",
    "reglages": "ms-settings:", "calculator": "calculator:",
    "calculatrice": "calculator:", "store": "ms-windows-store:",
    "microsoft store": "ms-windows-store:", "spotify": "spotify:",
    "explorer": "shell:MyComputerFolder",
    "explorateur": "shell:MyComputerFolder",
    "explorateur de fichiers": "shell:MyComputerFolder",
    "file explorer": "shell:MyComputerFolder",
}  # fmt: skip

TLDS = (
    "com|fr|net|org|io|ai|be|ch|ca|lu|dev|app|co|uk|de|es|it|nl|pt|eu|tv|gg|me|"
    "edu|gov|info|us|so|xyz|ly|to|fm"
)
URL_RE = re.compile(
    rf"^(https?://\S+|www\.\S+|[\w-]+(\.[\w-]+)*\.({TLDS})(/\S*)?)$", re.I
)
URI_RE = re.compile(r"^[a-z][a-z0-9+.-]{1,30}:(?![\\/]{1}[^/]).*$", re.I)
SAFE_URI_SCHEMES = {
    "spotify", "ms-settings", "calculator", "ms-windows-store", "mailto",
    "shell", "msteams", "discord", "steam", "zoommtg", "obsidian", "notion",
    "whatsapp", "tg", "slack", "vscode", "outlookmail", "outlookcal",
}  # fmt: skip


def launch(target: str) -> None:
    """Hand a URL, URI, file, folder or app id to the operating system."""
    if SYSTEM == "Windows":
        if target.startswith("shell:AppsFolder\\"):
            subprocess.Popen(["explorer.exe", target])  # noqa: S603, S607
        else:
            os.startfile(target)  # type: ignore[attr-defined]  # noqa: S606
    elif SYSTEM == "Darwin":
        subprocess.Popen(["open", target])  # noqa: S603, S607
    else:
        subprocess.Popen(  # noqa: S603
            ["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )


def open_target(target: str) -> str:
    """Open an app, website, file or folder. Returns what was opened."""
    target = (target or "").strip().strip('"')
    if not target:
        raise PCError("Say what to open.")
    key = normalize(target)

    if key in FOLDERS:
        folder = known_folder(FOLDERS[key])
        launch(str(folder))
        return f"Opened the folder {folder}."

    if URL_RE.match(target) and " " not in target and not Path(target).exists():
        url = target if "://" in target else "https://" + target
        webbrowser.open(url)
        return f"Opened {url} in the browser."

    scheme = target.split(":", 1)[0].lower()
    if URI_RE.match(target) and len(scheme) > 1:
        if scheme not in SAFE_URI_SCHEMES:
            raise PCError(f"Links starting with {scheme}: are not opened directly.")
        launch(target.replace(" ", "%20"))
        return f"Opened {target}."

    path = Path(os.path.expandvars(target)).expanduser()
    if path.is_absolute() or target.startswith(("~", ".")):
        if not path.exists():
            raise PCError(f"{path} does not exist.")
        if is_secret(path):
            raise PCError("That file holds secrets: it is never opened.")
        if path.is_file() and path.suffix.lower() in RUNNABLE:
            raise PCError(
                "That file runs a program: use pc_run (it needs the user's yes)."
            )
        launch(str(path))
        return f"Opened {path}."

    return open_app(target)


def known_folder(name: str) -> Path:
    home = Path.home()
    if not name:
        return home
    # OneDrive often moves Desktop/Documents/Pictures on Windows.
    for base in (home, Path(os.environ.get("OneDrive", "") or home)):
        candidate = base / name
        if candidate.is_dir():
            return candidate
    return home / name


# --------------------------------------------------------------- apps
@dataclass
class App:
    name: str
    app_id: str  # Windows AppUserModelID / path, macOS app path, Linux command


_apps_cache: tuple[float, list[App]] = (0.0, [])
APPS_CACHE_SECONDS = 600


def installed_apps(refresh: bool = False) -> list[App]:
    """Apps of the Start menu (Windows), /Applications (macOS) or .desktop files."""
    global _apps_cache
    stamp, apps = _apps_cache
    if apps and not refresh and time.time() - stamp < APPS_CACHE_SECONDS:
        return apps
    if SYSTEM == "Windows":
        apps = _windows_apps()
    elif SYSTEM == "Darwin":
        apps = _mac_apps()
    else:
        apps = _linux_apps()
    _apps_cache = (time.time(), apps)
    return apps


def _windows_apps() -> list[App]:
    # Get-StartApps lists every app of the Start menu, Store apps included
    # (Spotify, WhatsApp...), with the id that starts them.
    out = powershell(
        "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress",
        timeout=20,
    )
    try:
        data = json.loads(out or "[]")
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    return [
        App(d["Name"], d["AppID"]) for d in data if d.get("Name") and d.get("AppID")
    ]


def _mac_apps() -> list[App]:
    apps = []
    for root in (
        Path("/Applications"),
        Path("/System/Applications"),
        Path.home() / "Applications",
    ):
        if root.is_dir():
            apps += [App(p.stem, str(p)) for p in root.glob("*.app")]
    return apps


def _linux_apps() -> list[App]:
    apps = []
    roots = [Path("/usr/share/applications"), Path.home() / ".local/share/applications"]
    for root in roots:
        for file in root.glob("*.desktop") if root.is_dir() else []:
            try:
                text = file.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            name = re.search(r"^Name=(.+)$", text, re.M)
            if name and "NoDisplay=true" not in text:
                apps.append(App(name.group(1).strip(), file.stem))
    return apps


def find_app(name: str, apps: list[App] | None = None) -> App | None:
    """Best app for a spoken name ('spotify', 'vs code', 'word'...)."""
    apps = installed_apps() if apps is None else apps
    wanted = normalize(name)
    if not wanted:
        return None
    by_name = {normalize(a.name): a for a in apps}
    if wanted in by_name:
        return by_name[wanted]
    # "word" -> "Word", "Microsoft Word" before "WordPad"
    words = [a for n, a in by_name.items() if wanted in n.split()]
    if words:
        return min(words, key=lambda a: len(a.name))
    starts = [a for n, a in by_name.items() if n.startswith(wanted)]
    if starts:
        return min(starts, key=lambda a: len(a.name))
    contains = [a for n, a in by_name.items() if wanted in n]
    if contains:
        return min(contains, key=lambda a: len(a.name))
    close = difflib.get_close_matches(wanted, list(by_name), n=1, cutoff=0.75)
    return by_name[close[0]] if close else None


def open_app(name: str) -> str:
    app = find_app(name)
    if app is not None:
        if SYSTEM == "Windows":
            launch(f"shell:AppsFolder\\{app.app_id}")
        elif SYSTEM == "Darwin":
            launch(app.app_id)
        else:
            subprocess.Popen(  # noqa: S603
                ["gtk-launch", app.app_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        return f"Opened {app.name}."
    uri = WINDOWS_URIS.get(normalize(name)) if SYSTEM == "Windows" else None
    if uri:
        launch(uri)
        return f"Opened {name}."
    raise PCError(f"No app called {name!r} found. Try another name or a website.")


# --------------------------------------------------------------- shell
def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def powershell(script: str, timeout: int = COMMAND_TIMEOUT) -> str:
    """Run a PowerShell script (Windows) and return its output, or ''."""
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        return ""
    try:
        done = subprocess.run(  # noqa: S603
            [exe, "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_no_window(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout


def run_command(command: str, timeout: int = COMMAND_TIMEOUT) -> str:
    """Run a shell command (PowerShell on Windows, sh elsewhere)."""
    command = (command or "").strip()
    if not command:
        raise PCError("Give the command to run.")
    if SYSTEM == "Windows":
        exe = shutil.which("powershell") or shutil.which("pwsh") or "powershell"
        args = [exe, "-NoProfile", "-NonInteractive", "-Command", command]
    else:
        args = ["/bin/sh", "-c", command]
    try:
        done = subprocess.run(  # noqa: S603
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            cwd=Path.home(),
            creationflags=_no_window(),
        )
    except subprocess.TimeoutExpired:
        return f"Stopped after {timeout} s without finishing."
    except OSError as e:
        raise PCError(f"Could not run the command ({e}).") from e
    out = done.stdout.strip()
    err = done.stderr.strip()
    parts = [f"exit code {done.returncode}"]
    if out:
        parts.append(out)
    if err:
        parts.append("errors:\n" + err)
    return _cap("\n".join(parts))


# --------------------------------------------------------------- files
SKIP_DIRS = {
    "appdata", "node_modules", ".git", "$recycle.bin", "__pycache__", ".venv",
    "venv", ".cache", "library", ".rubai", ".npm", ".cargo", ".rustup",
}  # fmt: skip
MAX_RESULTS = 20
MAX_SCANNED = 60000
SEARCH_SECONDS = 6.0


def search_roots() -> list[Path]:
    home = Path.home()
    roots = [
        known_folder(n)
        for n in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")
    ]
    onedrive = os.environ.get("OneDrive")
    if onedrive:
        roots.append(Path(onedrive))
    roots.append(home)
    seen, unique = set(), []
    for r in roots:
        if r.is_dir() and r not in seen:
            seen.add(r)
            unique.append(r)
    return unique


def find_files(query: str, folder: str = "") -> str:
    """Files and folders whose name holds every word of the query."""
    words = normalize(query).split()
    if not words:
        raise PCError("Give words from the file name.")
    if folder:
        key = normalize(folder)
        root = (
            known_folder(FOLDERS[key]) if key in FOLDERS else Path(folder).expanduser()
        )
        if not root.is_dir():
            raise PCError(f"{root} is not a folder.")
        roots = [root]
    else:
        roots = search_roots()

    found: list[Path] = []
    seen: set[str] = set()
    scanned = 0
    deadline = time.monotonic() + SEARCH_SECONDS
    for root in roots:
        stack = [root]
        while stack and len(found) < MAX_RESULTS:
            if scanned > MAX_SCANNED or time.monotonic() > deadline:
                stack.clear()
                break
            current = stack.pop()
            try:
                entries = list(os.scandir(current))
            except OSError:
                continue
            for entry in entries:
                scanned += 1
                name = entry.name
                if name.startswith(".") or normalize(name) in SKIP_DIRS:
                    continue
                path = Path(entry.path)
                is_dir = entry.is_dir(follow_symlinks=False)
                if is_dir:
                    stack.append(path)
                if is_secret(path) or entry.path in seen:
                    continue
                if all(w in normalize(name) for w in words):
                    seen.add(entry.path)
                    found.append(path)
                    if len(found) >= MAX_RESULTS:
                        break
    if not found:
        return "No file found."
    lines = []
    for p in found:
        try:
            stat = p.stat()
        except OSError:
            continue
        when = time.strftime("%Y-%m-%d", time.localtime(stat.st_mtime))
        kind = "folder" if p.is_dir() else f"{stat.st_size // 1024} KB"
        lines.append(f"{p} | {kind} | {when}")
    return "\n".join(lines)


def read_file(path: str) -> str:
    """Text of a file (the start of it when it is long)."""
    file = Path(os.path.expandvars(path or "")).expanduser()
    if not file.is_file():
        raise PCError(f"{file} is not a file.")
    if is_secret(file):
        raise PCError("That file holds secrets: it is never read.")
    with file.open("rb") as f:
        raw = f.read(MAX_FILE_CHARS * 4)
    if b"\x00" in raw[:4096]:
        raise PCError("That is not a text file. pc_open can open it in its app.")
    text = raw.decode("utf-8", errors="replace")
    return _cap(text, MAX_FILE_CHARS)


# --------------------------------------------------------------- Windows API
_prototypes_set = False


def _user32():
    if SYSTEM != "Windows":
        raise PCError("This works on Windows only for now.")
    _set_prototypes()
    return ctypes.windll.user32  # type: ignore[attr-defined]


def _set_prototypes() -> None:
    """Declare the Windows functions used here, so 64-bit handles stay intact."""
    global _prototypes_set
    if _prototypes_set:
        return
    from ctypes import wintypes as w

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    for name, args, res in [
        ("IsWindowVisible", [w.HWND], w.BOOL),
        ("IsIconic", [w.HWND], w.BOOL),
        ("GetWindowTextLengthW", [w.HWND], ctypes.c_int),
        ("GetWindowTextW", [w.HWND, w.LPWSTR, ctypes.c_int], ctypes.c_int),
        ("GetWindowThreadProcessId", [w.HWND, ctypes.POINTER(w.DWORD)], w.DWORD),
        ("ShowWindow", [w.HWND, ctypes.c_int], w.BOOL),
        ("SetForegroundWindow", [w.HWND], w.BOOL),
        ("PostMessageW", [w.HWND, w.UINT, w.WPARAM, w.LPARAM], w.BOOL),
        ("SendInput", [w.UINT, ctypes.c_void_p, ctypes.c_int], w.UINT),
        ("keybd_event", [w.BYTE, w.BYTE, w.DWORD, ctypes.c_size_t], None),
    ]:
        fn = getattr(user32, name)
        fn.argtypes, fn.restype = args, res
    for name, args, res in [
        ("OpenProcess", [w.DWORD, w.BOOL, w.DWORD], w.HANDLE),
        ("CloseHandle", [w.HANDLE], w.BOOL),
        (
            "QueryFullProcessImageNameW",
            [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)],
            w.BOOL,
        ),
    ]:
        fn = getattr(kernel32, name)
        fn.argtypes, fn.restype = args, res
    _prototypes_set = True


VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D,
    "shift": 0x10, "ctrl": 0x11, "control": 0x11, "alt": 0x12, "pause": 0x13,
    "capslock": 0x14, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "printscreen": 0x2C, "insert": 0x2D, "delete": 0x2E, "del": 0x2E,
    "win": 0x5B, "windows": 0x5B, "cmd": 0x5B, "menu": 0x5D,
    "volume_mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF,
    "next_track": 0xB0, "previous_track": 0xB1, "stop": 0xB2,
    "play_pause": 0xB3,
}  # fmt: skip
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D}
MODIFIERS = {0x10, 0x11, 0x12, 0x5B}


def parse_keys(combo: str) -> list[int]:
    """'ctrl+shift+esc' -> virtual key codes, modifiers first."""
    codes = []
    for raw in re.split(r"\s*\+\s*", (combo or "").strip().lower()):
        if not raw:
            continue
        if raw in VK:
            codes.append(VK[raw])
        elif re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", raw):
            codes.append(0x70 + int(raw[1:]) - 1)
        elif len(raw) == 1 and raw.isalnum():
            codes.append(ord(raw.upper()))
        else:
            raise PCError(f"Unknown key {raw!r}.")
    if not codes:
        raise PCError("Give the keys to press, like ctrl+c or alt+tab.")
    return sorted(codes, key=lambda c: c not in MODIFIERS)


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTUNION)]


KEYEVENTF_EXTENDEDKEY = 0x1
KEYEVENTF_KEYUP = 0x2
KEYEVENTF_UNICODE = 0x4


def _key_input(vk: int = 0, scan: int = 0, flags: int = 0) -> _INPUT:
    item = _INPUT(type=1)
    item.u.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
    return item


def _send(inputs: list[_INPUT]) -> None:
    user32 = _user32()
    array = (_INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), array, ctypes.sizeof(_INPUT))


def press_keys(combo: str) -> str:
    codes = parse_keys(combo)
    _user32()
    down = [
        _key_input(c, 0, KEYEVENTF_EXTENDEDKEY if c in EXTENDED else 0) for c in codes
    ]
    up = [
        _key_input(
            c, 0, KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if c in EXTENDED else 0)
        )
        for c in reversed(codes)
    ]
    _send(down + up)
    return f"Pressed {combo}."


def type_text(text: str) -> str:
    if not text:
        raise PCError("Give the text to type.")
    _user32()
    inputs = []
    for char in text:
        if char == "\n":
            inputs += [_key_input(0x0D), _key_input(0x0D, 0, KEYEVENTF_KEYUP)]
            continue
        for unit in _utf16_units(char):
            inputs += [
                _key_input(0, unit, KEYEVENTF_UNICODE),
                _key_input(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
            ]
    _send(inputs)
    return f"Typed {len(text)} characters."


def _utf16_units(char: str) -> list[int]:
    data = char.encode("utf-16-le")
    return [int.from_bytes(data[i : i + 2], "little") for i in range(0, len(data), 2)]


# --------------------------------------------------------------- media
MEDIA_ACTIONS = [
    "play_pause",
    "next",
    "previous",
    "stop",
    "volume_up",
    "volume_down",
    "mute",
]
MEDIA_VK = {
    "play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2,
    "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD,
}  # fmt: skip
PLAYERCTL = {
    "play_pause": "play-pause",
    "next": "next",
    "previous": "previous",
    "stop": "stop",
}


def media(action: str, steps: int = 1) -> str:
    """Media keys: play/pause, tracks, volume (each volume step is about 2%)."""
    if action not in MEDIA_VK:
        raise PCError(f"Unknown media action {action!r}.")
    steps = max(1, min(int(steps or 1), 50)) if action.startswith("volume_") else 1
    if SYSTEM == "Windows":
        user32 = _user32()
        vk = MEDIA_VK[action]
        for _ in range(steps):
            user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY, 0)
            user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
        return f"Done: {action.replace('_', ' ')}" + (
            f" x{steps}." if steps > 1 else "."
        )
    if SYSTEM == "Linux":
        if action in PLAYERCTL and shutil.which("playerctl"):
            run_command(f"playerctl {PLAYERCTL[action]}")
            return f"Done: {action}."
        if action.startswith("volume_") or action == "mute":
            change = {"volume_up": f"+{2 * steps}%", "volume_down": f"-{2 * steps}%"}
            arg = (
                "set-sink-mute @DEFAULT_SINK@ toggle"
                if action == "mute"
                else (f"set-sink-volume @DEFAULT_SINK@ {change[action]}")
            )
            if shutil.which("pactl"):
                run_command(f"pactl {arg}")
                return f"Done: {action}."
    if SYSTEM == "Darwin" and action in {"volume_up", "volume_down", "mute"}:
        script = {
            "volume_up": f"set volume output volume ((output volume of (get volume settings)) + {2 * steps})",
            "volume_down": f"set volume output volume ((output volume of (get volume settings)) - {2 * steps})",
            "mute": "set volume output muted not (output muted of (get volume settings))",
        }[action]
        subprocess.run(["osascript", "-e", script], check=False)  # noqa: S603, S607
        return f"Done: {action}."
    raise PCError(f"{action} is not supported on {SYSTEM} yet.")


# --------------------------------------------------------------- windows
@dataclass
class Window:
    handle: int
    title: str
    program: str


def list_windows() -> list[Window]:
    """Visible windows with a title (Windows)."""
    user32 = _user32()
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    windows: list[Window] = []
    from ctypes import wintypes as w

    proc = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)  # type: ignore[attr-defined]
    user32.EnumWindows.argtypes = [proc, w.LPARAM]

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        program = ""
        handle = kernel32.OpenProcess(0x1000, False, pid.value)
        if handle:
            size = ctypes.c_ulong(512)
            path = ctypes.create_unicode_buffer(512)
            if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                program = Path(path.value).stem
            kernel32.CloseHandle(handle)
        if program.lower() not in {
            "textinputhost",
            "applicationframehost",
            "shellexperiencehost",
        }:
            windows.append(Window(int(hwnd), buf.value, program))
        return True

    user32.EnumWindows(proc(callback), 0)
    return [
        w
        for w in windows
        if w.title not in {"Program Manager", "Settings"} or w.program
    ]


def match_windows(name: str, windows: list[Window]) -> list[Window]:
    wanted = normalize(name)
    return [
        w
        for w in windows
        if wanted and (wanted in normalize(w.title) or wanted == normalize(w.program))
    ]


def describe_windows() -> str:
    if SYSTEM != "Windows":
        return run_command("ps -eo comm= | sort -u | head -60")
    windows = list_windows()
    if not windows:
        return "No open window."
    return "\n".join(f"{w.program} | {w.title}" for w in windows[:40])


def focus_window(name: str) -> str:
    user32 = _user32()
    found = match_windows(name, list_windows())
    if not found:
        raise PCError(f"No open window matches {name!r}. Use pc_open to start it.")
    hwnd = found[0].handle
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # Windows only lets the foreground app give the focus away; a tap on Alt
    # makes this process count as the one the user is using.
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, KEYEVENTF_KEYUP, 0)
    user32.SetForegroundWindow(hwnd)
    return f"Brought {found[0].title} to the front."


def close_app(name: str) -> str:
    """Ask the matching windows to close (like clicking X: unsaved work is asked about)."""
    if SYSTEM != "Windows":
        if SYSTEM == "Darwin":
            subprocess.run(["osascript", "-e", f'quit app "{name}"'], check=False)  # noqa: S603, S607
            return f"Asked {name} to quit."
        raise PCError("Closing apps works on Windows and macOS for now.")
    user32 = _user32()
    found = match_windows(name, list_windows())
    if not found:
        raise PCError(f"No open window matches {name!r}.")
    for w in found:
        user32.PostMessageW(w.handle, 0x0010, 0, 0)  # WM_CLOSE
    titles = ", ".join(sorted({w.program or w.title for w in found}))
    return f"Asked to close: {titles}."


def system_status() -> str:
    """Short status of the computer: name, OS, battery when there is one."""
    parts = [f"{platform.node()} | {platform.system()} {platform.release()}"]
    if SYSTEM == "Windows":

        class _POWER(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_byte),
                ("BatteryFlag", ctypes.c_byte),
                ("BatteryLifePercent", ctypes.c_byte),
                ("SystemStatusFlag", ctypes.c_byte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong),
            ]

        status = _POWER()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):  # type: ignore[attr-defined]
            pct = status.BatteryLifePercent & 0xFF
            if pct != 255:
                plugged = "charging" if status.ACLineStatus == 1 else "on battery"
                parts.append(f"battery {pct}% ({plugged})")
    total, used, free = shutil.disk_usage(Path.home())
    parts.append(f"disk {free // 2**30} GB free of {total // 2**30} GB")
    parts.append(f"python {sys.version.split()[0]}")
    return " | ".join(parts)
