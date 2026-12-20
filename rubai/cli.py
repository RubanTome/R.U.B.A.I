"""The `rubai` command: start everything with one line, with a banner.

rubai            same as "rubai start"
rubai start      start the server, wait until it answers, open the browser
rubai doctor     check what R.U.B.A.I needs on this computer
rubai pc ...     run the PC agent (same options as python -m rubai.pc_agent)
rubai update     download the latest version and its dependencies
rubai version    print the version
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path

import httpx

from . import __version__

ROOT = Path(__file__).resolve().parent.parent

# The emblem of web/logo.svg (a neon R inside a broken ring, crossed by an
# orbit), drawn with half blocks: two pixels per character cell.
EMBLEM = [
    "            ▄▄▄▄▄▄",
    "        ▄▄██▀▀▀▀▀▀    ▄▄",
    "     ▄▄█▀▀            ▀▀█▄",
    "    ▄█▀                  ▀█▄▄▄",
    "   ██   ▄▄▄▄▄▄▄▄▄▄▄▄▄▄     ████▄",
    "  ██    ▀▀█████████████▄    ██▄█",
    " ██▀       ▀▀▄▄     █████   ▄██",
    " ██        ▄███ ▄▄▄████▀  ▄█▀██",
    " ██▄       ████ ██████▄▄█▀▀  ██",
    " ███       ████  ▀█████      █",
    "▄ ██       ██████▀▀████▄    ▄█",
    "▀████▄▄▄██▀▀▀▀▀     ▀▀▀▀   ██",
    "    ▀█▄                  ▄█▀",
    "     ▀▀█▄▄            ▄▄█▀",
    "        ▀▀██▄▄▄▄▄▄▄▄██▀▀",
    "            ▀▀▀▀▀▀▀▀",
]

WORDMARK = [
    "██████╗    ██╗   ██╗   ██████╗     █████╗    ██╗",
    "██╔══██╗   ██║   ██║   ██╔══██╗   ██╔══██╗   ██║",
    "██████╔╝   ██║   ██║   ██████╔╝   ███████║   ██║",
    "██╔══██╗   ██║   ██║   ██╔══██╗   ██╔══██║   ██║",
    "██║  ██║██╗╚██████╔╝██╗██████╔╝██╗██║  ██║██╗██║",
    "╚═╝  ╚═╝╚═╝ ╚═════╝ ╚═╝╚═════╝ ╚═╝╚═╝  ╚═╝╚═╝╚═╝",
]

# The colors of the logo, from the top of the R to the bottom.
GRADIENT = [(238, 250, 255), (127, 208, 255), (47, 168, 255), (11, 95, 224)]
ACCENT = (127, 208, 255)
DIM = (110, 130, 155)
OK = (90, 220, 150)
WARN = (255, 196, 90)
BAD = (255, 110, 110)


# --- Terminal output ------------------------------------------------------


def _enable_ansi() -> bool:
    """True when colors can be printed (and turns them on in old Windows consoles)."""
    if os.getenv("NO_COLOR") or not sys.stdout.isatty():
        return False
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                # ENABLE_VIRTUAL_TERMINAL_PROCESSING
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:
            return False
    return True


COLOR = False


def paint(text: str, rgb: tuple[int, int, int], bold: bool = False) -> str:
    if not COLOR or not text:
        return text
    r, g, b = rgb
    return f"\033[{'1;' if bold else ''}38;2;{r};{g};{b}m{text}\033[0m"


def _mix(t: float) -> tuple[int, int, int]:
    """The gradient color at t, between 0 (top) and 1 (bottom)."""
    t = min(max(t, 0.0), 1.0) * (len(GRADIENT) - 1)
    i = min(int(t), len(GRADIENT) - 2)
    f = t - i
    a, b = GRADIENT[i], GRADIENT[i + 1]
    return tuple(round(a[k] + (b[k] - a[k]) * f) for k in range(3))  # type: ignore[return-value]


def _gradient(lines: list[str]) -> list[str]:
    n = max(len(lines) - 1, 1)
    return [paint(line, _mix(i / n), bold=True) for i, line in enumerate(lines)]


def _width(text: str) -> int:
    """Length of a line without its color codes."""
    out, skip = 0, False
    for ch in text:
        if ch == "\033":
            skip = True
        elif skip and ch == "m":
            skip = False
        elif not skip:
            out += 1
    return out


def _setup_console() -> None:
    global COLOR
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    COLOR = _enable_ansi()


# --- What R.U.B.A.I needs -------------------------------------------------


@dataclass
class Check:
    name: str
    ok: bool | None  # None = optional and missing
    detail: str


def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return (
            s.connect_ex(("127.0.0.1" if host in ("0.0.0.0", "") else host, port)) != 0
        )


def _running_rubai(url: str) -> dict | None:
    """The health of a R.U.B.A.I already answering at url, if there is one."""
    try:
        r = httpx.get(f"{url}/api/health", timeout=1.5, trust_env=False)
        if r.status_code == 200 and r.json().get("status") == "ok":
            return r.json()
    except (httpx.HTTPError, ValueError):
        pass
    return None


def _ollama_up(base_url: str) -> bool:
    root = base_url.rstrip("/").removesuffix("/v1")
    try:
        return (
            httpx.get(f"{root}/api/version", timeout=1.0, trust_env=False).status_code
            == 200
        )
    except httpx.HTTPError:
        return False


def _claude_path() -> str | None:
    return shutil.which("claude")


def checks() -> list[Check]:
    from .config import settings
    from .providers import startup_provider

    provider = startup_provider()
    py = sys.version_info
    out = [
        Check(
            "Python",
            py >= (3, 11),
            f"{py.major}.{py.minor}.{py.micro}"
            + ("" if py >= (3, 11) else " (3.11+ needed)"),
        )
    ]
    claude = _claude_path()
    out.append(
        Check(
            "Claude Code",
            bool(claude) if provider == "claude-code" else (True if claude else None),
            "found" if claude else "not found: https://code.claude.com/docs/en/setup",
        )
    )
    ollama = _ollama_up(settings.ollama_url)
    out.append(
        Check(
            "Ollama",
            ollama if provider == "ollama" else (True if ollama else None),
            "running" if ollama else "not running (only needed for the Ollama brain)",
        )
    )
    env = ROOT / ".env"
    out.append(
        Check(
            "Settings",
            True,
            ".env"
            if env.exists()
            else "defaults (copy .env.example to .env to change them)",
        )
    )
    free = _port_free(settings.host, settings.port)
    out.append(
        Check(
            f"Port {settings.port}",
            free,
            "free" if free else "already in use (set RUBAI_PORT or use --port)",
        )
    )
    return out


def _mark(ok: bool | None) -> str:
    if ok:
        return paint("●", OK)
    if ok is None:
        return paint("○", DIM)
    return paint("●", BAD)


# --- Banner ---------------------------------------------------------------


def _info_lines(url: str) -> list[str]:
    from .config import settings
    from .providers import PROVIDERS, startup_provider
    from .tts import default_voice

    provider = PROVIDERS[startup_provider()]
    stt = {
        "auto": "Auto (browser, Whisper as fallback)",
        "browser": "Browser",
        "local": "Whisper (local)",
    }
    rows = [
        ("Version", f"v{_version()}"),
        ("Address", url),
        ("Brain", provider.label + (f" · {settings.model}" if settings.model else "")),
        ("Speech", stt.get(settings.stt, settings.stt)),
        ("Voice", default_voice()),
        ("Language", settings.language),
        ("PC control", settings.pc_control_mode),
    ]
    return [
        f"{paint(k.ljust(11), DIM)}{paint(v, ACCENT) if k == 'Address' else v}"
        for k, v in rows
    ]


def _version() -> str:
    try:
        return (ROOT / "version.txt").read_text(encoding="utf-8").strip() or __version__
    except OSError:
        return __version__


def _columns() -> int:
    return shutil.get_terminal_size((100, 30)).columns


def banner(url: str) -> str:
    cols = _columns()
    emblem = _gradient(EMBLEM)
    right = (
        _gradient(WORDMARK)
        + ["", paint("Your personal J.A.R.V.I.S, powered by Claude", DIM), ""]
        + _info_lines(url)
    )
    pad = max(len(line) for line in EMBLEM) + 4
    if cols < pad + max(len(line) for line in WORDMARK) + 2:
        # Narrow terminal: the emblem, then the text under it.
        return "\n".join(["", *emblem, "", *right, ""])
    top = max((len(EMBLEM) - len(right)) // 2, 0)
    right = [""] * top + right
    lines = []
    for i in range(max(len(emblem), len(right))):
        left = emblem[i] if i < len(emblem) else ""
        left += " " * (pad - _width(left))
        lines.append("  " + left + (right[i] if i < len(right) else ""))
    return "\n".join(["", *lines, ""])


def _rule() -> str:
    cols = min(_columns(), 100)
    return paint("─" * (cols - 4), DIM)


# --- Commands -------------------------------------------------------------


def _open_browser(url: str, app: bool) -> None:
    if app:
        # A window without tabs or address bar (Edge and Chrome accept --app).
        for exe in ("msedge", "chrome", "google-chrome", "chromium", "brave"):
            try:
                if os.name == "nt":
                    subprocess.Popen(
                        ["cmd", "/c", "start", "", exe, f"--app={url}"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    return
                if shutil.which(exe):
                    subprocess.Popen([exe, f"--app={url}"], start_new_session=True)
                    return
            except OSError:
                continue
    webbrowser.open(url)


def _wait_ready(url: str, open_browser: bool, app: bool, stop: threading.Event) -> None:
    """Wait until the server answers, then say so and open the browser."""
    start = time.monotonic()
    health = None
    while not stop.is_set() and time.monotonic() - start < 120:
        health = _running_rubai(url)
        if health:
            break
        stop.wait(0.3)
    if not health:
        return
    took = time.monotonic() - start
    ready = health.get("ready")
    skills = len(health.get("skills") or [])
    print(
        f"\n  {paint('●', OK)} {paint('Online', OK, bold=True)}  {paint(url, ACCENT)}"
        f"  {paint(f'in {took:.1f} s', DIM)}"
    )
    print(f"  {paint('Model'.ljust(11), DIM)}{health.get('model') or '-'}")
    print(f"  {paint('Skills'.ljust(11), DIM)}{skills} loaded")
    if not ready and health.get("setup_hint"):
        print(f"  {paint('!', WARN)} {health['setup_hint']}")
    print(f"\n  {paint('Ctrl+C to stop.', DIM)}\n")
    if open_browser:
        _open_browser(url, app)


def cmd_start(args: argparse.Namespace) -> int:
    if args.host:
        os.environ["RUBAI_HOST"] = args.host
    if args.port:
        os.environ["RUBAI_PORT"] = str(args.port)
    from .config import settings

    host = args.host or settings.host
    port = args.port or settings.port
    url = f"http://localhost:{port}"
    print(banner(url))

    running = _running_rubai(url)
    if running:
        print(
            f"  {paint('●', OK)} R.U.B.A.I is already running at {paint(url, ACCENT)}.\n"
        )
        if not args.no_browser:
            _open_browser(url, args.app)
        return 0
    if not _port_free(host, port):
        print(
            f"  {paint('●', BAD)} Port {port} is used by another program."
            " Close it or start with: rubai start --port 8001\n"
        )
        return 1
    problems = [c for c in checks() if c.ok is False and not c.name.startswith("Port")]
    for c in problems:
        print(f"  {paint('!', WARN)} {c.name}: {c.detail}")
    print("  " + _rule())
    print(f"  {paint('Starting...', DIM)}")

    import uvicorn

    stop = threading.Event()
    waiter = threading.Thread(
        target=_wait_ready, args=(url, not args.no_browser, args.app, stop), daemon=True
    )
    waiter.start()
    try:
        uvicorn.run(
            "rubai.server:app",
            host=host,
            port=port,
            log_level="info" if args.verbose else "warning",
        )
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
    print(f"\n  {paint('R.U.B.A.I stopped.', DIM)} See you soon.\n")
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    from .config import settings

    print(banner(f"http://localhost:{settings.port}"))
    results = checks()
    for c in results:
        print(f"  {_mark(c.ok)} {c.name.ljust(12)} {c.detail}")
    print()
    return 1 if any(c.ok is False for c in results) else 0


def cmd_pc(argv: list[str]) -> int:
    from . import pc_agent

    return pc_agent.main(argv)


def cmd_update(_args: argparse.Namespace) -> int:
    if not (ROOT / ".git").exists():
        print("This copy of R.U.B.A.I was not downloaded with git: update it by hand.")
        return 1
    steps = [
        ["git", "-C", str(ROOT), "pull", "--ff-only"],
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-q",
            "-r",
            str(ROOT / "requirements.txt"),
        ],
    ]
    # The code itself needs no reinstall: "pip install -e" points to this folder
    # (and Windows would refuse to replace rubai.exe while it runs).
    for step in steps:
        print(
            paint(
                "$ "
                + " ".join(
                    Path(step[0]).name if i == 0 else a for i, a in enumerate(step)
                ),
                DIM,
            )
        )
        if subprocess.call(step) != 0:
            print(paint("Update stopped: see the error above.", BAD))
            return 1
    print(paint(f"R.U.B.A.I is up to date (v{_version()}).", OK))
    return 0


def cmd_version(_args: argparse.Namespace) -> int:
    print(f"R.U.B.A.I v{_version()}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rubai", description="R.U.B.A.I, your personal voice assistant."
    )
    sub = parser.add_subparsers(dest="command")

    start = sub.add_parser("start", help="start R.U.B.A.I and open it in the browser")
    start.add_argument("--port", type=int, help="port to listen on (default 8000)")
    start.add_argument("--host", help="address to listen on (default 127.0.0.1)")
    start.add_argument(
        "--no-browser", action="store_true", help="do not open the browser"
    )
    start.add_argument(
        "--app", action="store_true", help="open in an app window (Edge or Chrome)"
    )
    start.add_argument(
        "-v", "--verbose", action="store_true", help="show every request"
    )
    start.set_defaults(func=cmd_start)

    doctor = sub.add_parser("doctor", help="check what R.U.B.A.I needs")
    doctor.set_defaults(func=cmd_doctor)

    # Handled in main(): its options are the PC agent's own.
    sub.add_parser(
        "pc", help="let a R.U.B.A.I server control this PC (rubai pc --help)"
    )

    update = sub.add_parser("update", help="download the latest version")
    update.set_defaults(func=cmd_update)

    version = sub.add_parser("version", help="print the version")
    version.set_defaults(func=cmd_version)
    return parser


def main(argv: list[str] | None = None) -> int:
    _setup_console()
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["pc"]:
        return cmd_pc(argv[1:])
    parser = build_parser()
    args = parser.parse_args(argv or ["start"])
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
