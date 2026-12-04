#!/usr/bin/env python3
"""Tray icon for the Discord presence daemon.

GTK3 + AppIndicator, no Qt. The menu is the interface; the only window is
the one that takes an Application ID, since a menu cannot take text.
It drives the systemd user service, decides which apps Discord gets to see,
and keeps its own look in the same config file the daemon reads.
"""
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
try:  # the maintained fork on most distros, the old name on the rest
    gi.require_version("AyatanaAppIndicator3", "0.1")
    from gi.repository import AyatanaAppIndicator3 as AppIndicator3
except (ImportError, ValueError):
    gi.require_version("AppIndicator3", "0.1")
    from gi.repository import AppIndicator3
from gi.repository import GLib, Gtk  # noqa: E402

APP = "discord-game-presence"
SERVICE = f"{APP}.service"
PROJECT_URL = "https://github.com/gabrielmf1998/Discord-Arrpc-Detector-KDE"

HOME = pathlib.Path.home()
CONFIG_HOME = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CACHE_HOME = pathlib.Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache"))
CONFIG = CONFIG_HOME / f"{APP}.json"
CACHE = CACHE_HOME / APP
ICONS = CACHE / "icons"
TRAY_SERVICE = f"{APP}-tray.service"
KDEGLOBALS = CONFIG_HOME / "kdeglobals"

REFRESH_SECONDS = 8
UPDATE_FIRST_CHECK = 45          # seconds after the tray starts
UPDATE_EVERY = 6 * 3600          # then every six hours
UPDATE_MODES = [("Install updates automatically", "auto"),
                ("Notify me, I click to install", "notify"),
                ("Never check", "off")]
PAUSES = [("15 minutes", 15), ("1 hour", 60), ("4 hours", 240), ("Until I resume", None)]
DETAIL_CHOICES = [("Everything: title, cover, links, buttons", "full"),
                  ("Title and cover, nothing clickable", "basic"),
                  ("Only the app name and time", "minimal")]
SHOW_CHOICES = [("Cover image", "thumbnail"), ("Links in the text", "links"),
                ("Buttons", "buttons"), ("Timer and progress bar", "time")]
# entries that play media; the daemon reads the same keys (MEDIA_DEFAULTS)
# True: YouTube in a browser, "site": the other browser sites, False: a player app
MEDIA_KEYS = {"youtube": True, "youtube-music": True, "stremio": False,
              "twitch": "site", "netflix": "site", "crunchyroll": "site", "spotify": "site"}
MEDIA_CHOICES = [("I have YouTube Premium (never \u201cAd\u201d)", "premium"),
                 ("Show ads as \u201cAd\u201d", "show_ads"),
                 ("Show browsing (home, channel, search)", "show_browsing"),
                 ("Show what I search", "show_search")]
PAUSE_MINUTES = [1, 5, 15, 30, 60]
KIND_LABELS = {"script": "installer script", "pacman": "pacman package",
               "deb": ".deb package", "rpm": ".rpm package", "appimage": "AppImage",
               "manual": "manual copy"}

COLORS = [
    # Discord's own palette
    ("Blurple", "#5865F2"),
    ("Green", "#57F287"),
    ("Yellow", "#FEE75C"),
    ("Fuchsia", "#EB459E"),
    ("Red", "#ED4245"),
    # Breeze/Plasma, to sit well next to a KDE tray
    ("Plasma Blue", "#3DAEE9"),
    ("Breeze Green", "#27AE60"),
    ("Breeze Orange", "#F67400"),
    ("Breeze Purple", "#9B59B6"),
    ("Breeze Teal", "#16A085"),
    ("Breeze Red", "#DA4453"),
    # neutrals, for panels that prefer monochrome icons
    ("White", "#FFFFFF"),
    ("Light Gray", "#BDC3C7"),
    ("Graphite", "#4E5058"),
    ("Near Black", "#232629"),
]
ACCENT = "accent"          # resolved from the current KDE color scheme
IDLE_COLOR = "#72767D"     # whenever the daemon is not running

SHAPES = [
    ("Blob", "blob"),
    ("Controller", "controller"),
    ("Broadcast", "broadcast"),
    ("Bolt", "bolt"),
    ("Chat", "chat"),
    ("Headset", "headset"),
    ("Rocket", "rocket"),
    ("Ghost", "ghost"),
    ("Dot", "dot"),
]

# Icons from the current icon theme (Breeze on KDE), for a tray that matches
# the rest of the panel instead of standing out.
THEME_ICONS = [
    ("Discord", "discord"),
    ("Discord (tray)", "discord-tray"),
    ("Vesktop", "vesktop"),
    ("Games", "applications-games"),
    ("Gamepad", "input-gaming"),
    ("Gaming settings", "preferences-desktop-gaming"),
    ("Multimedia", "applications-multimedia"),
    ("Recording", "media-record"),
    ("Network", "network-connect"),
    ("User online", "user-online"),
]

# Every shape is drawn here rather than shipped as a file, so a new color is
# just a re-render. The mask is what carves the eyes and buttons out.
SHAPE_SVG = {
    "blob": """
      <mask id="cut">
        <rect width="24" height="24" fill="#fff"/>
        <ellipse cx="9.3" cy="12.5" rx="1.6" ry="2" fill="#000"/>
        <ellipse cx="14.7" cy="12.5" rx="1.6" ry="2" fill="#000"/>
      </mask>
      <path mask="url(#cut)" fill="{color}" d="M4.6 6.4C6.9 5 9.4 4.3 12 4.3
        s5.1.7 7.4 2.1c1.9 2.6 2.7 5.7 2.3 8.8-.1.6-.5 1.1-1.1 1.4-1.3.6-2.7
        1.1-4.1 1.4l-.9-1.7c.5-.2 1-.4 1.5-.6-3.3 1.4-7 1.4-10.3 0 .5.2 1 .5
        1.5.6l-.9 1.7c-1.4-.3-2.8-.7-4.1-1.4-.5-.3-.9-.8-1-1.4-.4-3.1.4-6.2
        2.3-8.8Z"/>
    """,
    "controller": """
      <mask id="cut">
        <rect width="24" height="24" fill="#fff"/>
        <rect x="5.9" y="12.1" width="3.8" height="1.3" rx=".65" fill="#000"/>
        <rect x="7.15" y="10.85" width="1.3" height="3.8" rx=".65" fill="#000"/>
        <circle cx="15.7" cy="12" r="1" fill="#000"/>
        <circle cx="17.9" cy="14" r="1" fill="#000"/>
      </mask>
      <path mask="url(#cut)" fill="{color}" d="M8.2 7.5h7.6c3 0 5.2 2.4 5.2 5.4
        v3.6c0 1.5-1.2 2.7-2.7 2.7-.9 0-1.7-.4-2.2-1.1l-1.6-2.2H9.5l-1.6 2.2
        c-.5.7-1.3 1.1-2.2 1.1-1.5 0-2.7-1.2-2.7-2.7v-3.6c0-3 2.2-5.4 5.2-5.4Z"/>
    """,
    "broadcast": """
      <circle cx="12" cy="12" r="2.7" fill="{color}"/>
      <g fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round">
        <path d="M7.9 7.9a5.8 5.8 0 0 0 0 8.2"/>
        <path d="M16.1 7.9a5.8 5.8 0 0 1 0 8.2"/>
        <path d="M5.2 5.2a9.6 9.6 0 0 0 0 13.6"/>
        <path d="M18.8 5.2a9.6 9.6 0 0 1 0 13.6"/>
      </g>
    """,
    "bolt": """
      <path fill="{color}" d="M13.9 2 5.2 13.4h5.1L9.5 22l9.3-11.7h-5.5L13.9 2Z"/>
    """,
    "chat": """
      <mask id="cut">
        <rect width="24" height="24" fill="#fff"/>
        <circle cx="8.6" cy="11.4" r="1.15" fill="#000"/>
        <circle cx="12" cy="11.4" r="1.15" fill="#000"/>
        <circle cx="15.4" cy="11.4" r="1.15" fill="#000"/>
      </mask>
      <path mask="url(#cut)" fill="{color}" d="M12 3.4c5 0 9 3.4 9 7.7 0 4.2-4
        7.6-9 7.6-1 0-2-.1-2.9-.4l-4.6 2.3 1.4-4.1C3.4 15.2 3 13.2 3 11.1
        3 6.8 7 3.4 12 3.4Z"/>
    """,
    "headset": """
      <path fill="none" stroke="{color}" stroke-width="1.9" stroke-linecap="round"
        d="M4.7 14.6v-2.4a7.3 7.3 0 0 1 14.6 0v2.4"/>
      <rect x="2.6" y="13.1" width="4.1" height="6.3" rx="1.9" fill="{color}"/>
      <rect x="17.3" y="13.1" width="4.1" height="6.3" rx="1.9" fill="{color}"/>
    """,
    "rocket": """
      <mask id="cut">
        <rect width="24" height="24" fill="#fff"/>
        <circle cx="12" cy="9.4" r="1.6" fill="#000"/>
      </mask>
      <path mask="url(#cut)" fill="{color}" d="M12 1.8c2.9 2.4 4.6 6 4.6 9.8v3.3
        l-1.7 1.7H9.1l-1.7-1.7v-3.3c0-3.8 1.7-7.4 4.6-9.8Z"/>
      <path fill="{color}" d="M7.4 11.9 4.8 14.5v3.8l2.6-1.7v-4.7Zm9.2 0v4.7
        l2.6 1.7v-3.8l-2.6-2.6Z"/>
      <path fill="{color}" d="M10.4 18.4h3.2L12 22.2l-1.6-3.8Z"/>
    """,
    "ghost": """
      <mask id="cut">
        <rect width="24" height="24" fill="#fff"/>
        <circle cx="9.6" cy="10.9" r="1.25" fill="#000"/>
        <circle cx="14.4" cy="10.9" r="1.25" fill="#000"/>
      </mask>
      <path mask="url(#cut)" fill="{color}" d="M12 2.6c4 0 7.2 3.2 7.2 7.2v11.6
        l-2.4-1.8-2.4 1.8-2.4-1.8-2.4 1.8-2.4-1.8-2.4 1.8V9.8c0-4 3.2-7.2
        7.2-7.2Z"/>
    """,
    "dot": """
      <circle cx="12" cy="12" r="6.4" fill="{color}"/>
    """,
}


def run(*args, **kwargs):
    return subprocess.run(args, capture_output=True, text=True, **kwargs)


def systemctl(*args):
    return run("systemctl", "--user", *args)


def service_active():
    return systemctl("is-active", SERVICE).stdout.strip() == "active"


def service_states():
    """Read both units in one call to the user manager."""
    result = systemctl("show", "--property=Id,ActiveState,UnitFileState",
                       SERVICE, TRAY_SERVICE)
    states = {}
    for block in result.stdout.split("\n\n"):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if "Id" in fields:
            states[fields["Id"]] = fields
    return states


def restart_daemon():
    """Restart without waiting: stopping clears every presence first, which
    takes a few seconds, and the menu used to freeze for that long."""
    systemctl("--no-block", "restart", SERVICE)
    if Tray.current:
        Tray.current.refresh_soon()


def reload_daemon(daemon):
    """Apply a config change without restarting, when the daemon allows it.

    Display options and the end of a pause are read again on SIGHUP, so the
    presence never leaves Discord. A restart reconnects every app being
    shown and Discord slows down a client id that reconnects right away
    (about 12 s without presence, measured on Vesktop 1.6.9). Older daemons,
    or none running, fall back to the restart.
    """
    status = daemon_status(daemon)
    if status and status.get("reload") is True:
        try:
            os.kill(int(status["pid"]), signal.SIGHUP)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        else:
            if Tray.current:
                Tray.current.refresh_soon()
            return True
    if service_active():
        restart_daemon()
    return False


def app_icon():
    """The app's own icon for notifications: the one the tray installs with
    its menu entry, the one a package installs, or the themed name."""
    for path in [MENU_ICON] + [pathlib.Path(d) / f"icons/hicolor/scalable/apps/{APP}.svg"
                               for d in (os.environ.get("XDG_DATA_DIRS")
                                         or "/usr/local/share:/usr/share").split(":") if d]:
        if path.exists():
            return str(path)
    return APP


def notify_command(icon=None):
    """notify-send with the app icon (a missing theme icon showed up as a
    blank file) and the menu entry, so KDE puts the icon in the header too."""
    return ["notify-send", "-a", "Discord Presence", "-i", icon or app_icon(),
            "-h", "string:desktop-entry:discord-presence-tray"]


def notify(body, title="Discord Presence", icon=None):
    if shutil.which("notify-send"):
        subprocess.Popen(notify_command(icon) + [title, body])


def ask(title, body, actions, on_choice, icon=None):
    """A notification with buttons; on_choice(name) runs on the GTK thread.

    notify-send --action blocks until the notification goes away and prints
    the button that was clicked, so it waits on its own thread.
    """
    if not shutil.which("notify-send"):
        return

    def wait():
        command = notify_command(icon)
        for name, label in actions:
            command += ["-A", f"{name}={label}"]
        try:
            done = subprocess.run(command + [title, body], capture_output=True,
                                  text=True, timeout=24 * 3600)
        except (OSError, subprocess.TimeoutExpired):
            return
        choice = done.stdout.strip()
        if choice:
            GLib.idle_add(on_choice, choice)
    threading.Thread(target=wait, daemon=True).start()


def release_summary(notes, limit=180):
    """First real line of the release notes, without the Markdown."""
    for line in (notes or "").splitlines():
        line = re.sub(r"^[#>*+\-\s]+", "", line)          # heading, quote, bullet
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)  # [text](link)
        line = re.sub(r"\*\*|__|`", "", line).strip()
        if line:
            return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"
    return ""


def open_path(target):
    subprocess.Popen(["xdg-open", str(target)],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def kde_accent():
    """Accent color of the current KDE color scheme, as #rrggbb."""
    try:
        text = KDEGLOBALS.read_text(errors="replace")
    except OSError:
        return COLORS[0][1]
    for pattern in (r"^AccentColor=(\d+),(\d+),(\d+)",
                    r"^\[Colors:Selection\][^\[]*?^BackgroundNormal=(\d+),(\d+),(\d+)"):
        m = re.search(pattern, text, re.M | re.S)
        if m:
            return "#%02X%02X%02X" % tuple(int(v) for v in m.groups())
    return COLORS[0][1]


def load_daemon():
    """Import the daemon module to read its catalog, without running it.

    Packaged installs drop the daemon in /usr/bin with no .py suffix, so the
    loader is spelled out instead of inferred from the file name.
    """
    here = pathlib.Path(__file__).resolve().parent
    candidates = [os.environ.get("DGP_DAEMON"),
                  HOME / ".local/bin/discord-game-presence.py",
                  HOME / ".local/bin/discord-game-presence",
                  here / "discord-game-presence.py",
                  here / "discord-game-presence",
                  pathlib.Path("/usr/bin/discord-game-presence"),
                  pathlib.Path("/usr/local/bin/discord-game-presence")]
    for candidate in candidates:
        if not candidate or not pathlib.Path(candidate).is_file():
            continue
        loader = importlib.machinery.SourceFileLoader("dgp", str(candidate))
        spec = importlib.util.spec_from_loader("dgp", loader)
        module = importlib.util.module_from_spec(spec)
        try:
            loader.exec_module(module)
        except Exception:
            continue  # a broken daemon must not take the tray down with it
        return module
    return None


def read_config():
    try:
        data = json.loads(CONFIG.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_config(config):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n")


def daemon_status(daemon):
    """What the running daemon says it is publishing, or None.

    The daemon writes this file itself (see status_path() there) whenever a
    presence goes up or comes down, so the tray never has to repeat the
    detection to know. A file left by a daemon that died does not count.
    """
    if not daemon or not hasattr(daemon, "status_path"):
        return None
    try:
        data = json.loads(daemon.status_path().read_text())
        pid = int(data["pid"])
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            if b"discord-game-presence" not in f.read():
                return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return data if isinstance(data.get("showing"), dict) else None


def suggest_apps(daemon, known_ids, known_keys, refresh=False):
    """Running apps that Discord's catalog recognizes but we don't track.

    The work runs in a separate daemon process (--suggest): the catalog is
    13 MB of JSON and Python keeps most of that memory after a scan in a
    long-lived process, which is how the tray used to sit at 100 MB.
    """
    if not daemon or not hasattr(daemon, "suggest_running"):
        return []
    request = json.dumps({"known_ids": sorted(filter(None, known_ids)),
                          "known_keys": sorted(known_keys), "refresh": refresh})
    path = getattr(daemon, "__file__", None)
    if path:
        try:
            done = subprocess.run([sys.executable, "-I", path, "--suggest"], input=request,
                                  capture_output=True, text=True, timeout=120)
            found = json.loads(done.stdout) if done.returncode == 0 else None
            if isinstance(found, list):
                return found
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    try:  # no helper process: same work here, costs memory but still works
        apps = daemon.detectable_apps(force=refresh)
        return daemon.suggest_running(known_ids, known_keys, apps)
    except Exception:
        return []


# -------------------------------------------------------- Discord itself
# Process names of the clients that offer the IPC socket, and how to turn
# Rich Presence on in each. Vesktop is checked against its own settings
# screen (Vesktop Settings, Miscellaneous, "Rich Presence", 1.6.9).
DISCORD_CLIENTS = [
    ("vesktop", "Vesktop", "In Vesktop open Settings, Vesktop Settings, and turn on "
                           "“Rich Presence” under Miscellaneous. Then restart Vesktop."),
    ("equibop", "Equibop", "In Equibop settings turn on “Rich Presence” (arRPC), "
                           "then restart Equibop."),
    ("legcord", "Legcord", "In Legcord settings turn on Rich Presence (arRPC), then restart it."),
    ("armcord", "ArmCord", "In ArmCord settings turn on Rich Presence (arRPC), then restart it."),
    ("webcord", "WebCord", "WebCord has no Rich Presence socket. Use Vesktop or the official "
                           "Discord app."),
    ("discordcanary", "Discord Canary", "Restart Discord Canary. If it still fails, open it "
                                        "from a terminal and look for IPC errors."),
    ("discordptb", "Discord PTB", "Restart Discord PTB."),
    ("discord", "Discord", "Restart Discord. The Flatpak build also needs access to "
                           "$XDG_RUNTIME_DIR (it has it by default)."),
]
NO_CLIENT_HELP = ("Open Discord or Vesktop. Rich Presence only works with the desktop app, "
                  "not with discord.com in a browser.")
DEVELOPER_PORTAL = "https://discord.com/developers/applications"
APP_ID = re.compile(r"\d{17,21}")
ISSUE_URL = PROJECT_URL + "/issues/new"
REPORT_LINES = 25


def discord_clients(daemon):
    """Discord clients running now, as (name, help), most specific first."""
    procs = []
    if daemon and hasattr(daemon, "processes"):
        try:
            procs = daemon.processes()
        except Exception:
            procs = []
    names = set()
    for proc in procs:
        names |= {n.lower() for n in getattr(proc, "names", ()) or ()}
        names.add((getattr(proc, "comm", "") or "").lower())
    return [(label, text) for key, label, text in DISCORD_CLIENTS if key in names]


def discord_state(daemon):
    """("ok"|"off"|"closed", short label, help text or None)."""
    sockets = []
    if daemon and hasattr(daemon, "ipc_candidates"):
        try:
            sockets = daemon.ipc_candidates()
        except Exception:
            sockets = []
    clients = discord_clients(daemon)
    if sockets:
        name = clients[0][0] if clients else "Discord"
        return "ok", f"Discord: {name} ready", None
    if clients:
        name, text = clients[0]
        return "off", f"⚠  {name} has Rich Presence off", text
    return "closed", "⚠  Discord not found", NO_CLIENT_HELP


def os_release():
    for path in ("/etc/os-release", "/usr/lib/os-release"):
        try:
            text = pathlib.Path(path).read_text()
        except OSError:
            continue
        m = re.search(r'^PRETTY_NAME="?([^"\n]*)"?', text, re.M)
        if m:
            return m.group(1)
    return "unknown"


def clean_log(lines, names):
    """Log lines without anything a person might not want to publish.

    The daemon writes what it published ("publicou YouTube: <video title>")
    and paths. Only the app name stays; titles, links, quoted text and the
    home folder go.
    """
    home = str(HOME)
    known = sorted({n for n in names if n}, key=len, reverse=True)
    out = []
    for line in lines:
        line = line.rstrip()
        if not line:
            continue
        m = re.search(r"\bpublicou (.*)$", line)
        if m:
            rest = m.group(1)
            app = next((n for n in known if rest.startswith(n + ":") or rest == n), None)
            line = line[:m.start()] + f"publicou {app or '(an app)'}: (text hidden)"
        line = line.replace(home, "~")
        line = re.sub(r"https?://\S+", "<link>", line)
        line = re.sub(r"\"[^\"]*\"|'[^']*'|“[^”]*”", "\"…\"", line)
        out.append(line[:300])
    return out


class AppWindow(Gtk.Window):
    """Add a program of your own, or give a built-in entry its Application ID.

    The one window the tray has: an Application ID has to be pasted, and a
    menu cannot take text.
    """

    def __init__(self, tray, proc=None, entry=None, id_only=False, label=None):
        super().__init__(title=(f"{label or proc}: set Application ID" if id_only
                                else "Discord Presence: add an app"))
        self.tray, self.proc, self.id_only, self.label = tray, proc, id_only, label
        entry = entry or {}
        self.set_default_size(520, -1)
        self.set_border_width(14)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name("discord-game-presence")
        self.found_icon = None

        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.add(grid)
        row = 0

        def label(text, wrap=False, dim=False):
            widget = Gtk.Label(label=text, xalign=0)
            widget.set_line_wrap(wrap)
            widget.set_max_width_chars(60)
            if dim:
                widget.get_style_context().add_class("dim-label")
            return widget

        intro = ("Discord shows the name of the application that owns the ID. Create one "
                 "named like the app (“Twitch”, “My Game”) in the Developer "
                 "Portal, then copy its Application ID from General Information.")
        grid.attach(label(intro, wrap=True, dim=True), 0, row, 3, 1)
        row += 1

        if not id_only:
            grid.attach(label("Program"), 0, row, 1, 1)
            self.program = Gtk.ComboBoxText.new_with_entry()
            for name in self.running_programs():
                self.program.append_text(name)
            self.program.get_child().set_text(entry.get("exe") or proc or "")
            self.program.get_child().set_placeholder_text("process name, e.g. MyGame.exe")
            self.program.set_hexpand(True)
            self.program.connect("changed", lambda *_: self.check_running())
            grid.attach(self.program, 1, row, 2, 1)
            row += 1
            self.running = label("", dim=True)
            grid.attach(self.running, 1, row, 2, 1)
            row += 1

            grid.attach(label("Text on your profile"), 0, row, 1, 1)
            self.details = Gtk.Entry(text=entry.get("details") or "")
            self.details.set_placeholder_text("first line, e.g. the game name")
            grid.attach(self.details, 1, row, 2, 1)
            row += 1

            grid.attach(label("Second line"), 0, row, 1, 1)
            state = entry.get("state")
            self.state = Gtk.Entry(text=state if isinstance(state, str) else "Playing")
            grid.attach(self.state, 1, row, 2, 1)
            row += 1

        grid.attach(label("Application ID"), 0, row, 1, 1)
        self.app_id = Gtk.Entry(text=entry.get("client_id") or "")
        self.app_id.set_placeholder_text("17 to 21 digits")
        self.app_id.set_width_chars(22)
        self.app_id.set_hexpand(True)
        self.app_id.connect("changed", lambda *_: self.on_id_changed())
        grid.attach(self.app_id, 1, row, 1, 1)
        portal = Gtk.Button(label="Open Developer Portal")
        portal.connect("clicked", lambda *_: open_path(DEVELOPER_PORTAL))
        grid.attach(portal, 2, row, 1, 1)
        row += 1
        self.id_info = label("", dim=True)
        grid.attach(self.id_info, 1, row, 2, 1)
        row += 1

        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.destroy())
        self.save = Gtk.Button(label="Save")
        self.save.get_style_context().add_class("suggested-action")
        self.save.connect("clicked", lambda *_: self.on_save())
        buttons.pack_start(cancel, False, False, 0)
        buttons.pack_start(self.save, False, False, 0)
        grid.attach(buttons, 0, row, 3, 1)

        self.lookup_serial = 0
        self.on_id_changed()
        if not id_only:
            self.check_running()
        self.show_all()

    def running_programs(self):
        """Programs open now that are worth naming: the user's own, not the
        desktop's (anything a game, launcher or Wine starts)."""
        daemon = self.tray.daemon
        if not daemon or not hasattr(daemon, "processes"):
            return []
        system = getattr(daemon, "SYSTEM_PREFIXES", ("/usr/",))
        names = set()
        for proc in daemon.processes():
            name = getattr(proc, "prog", "") or ""
            exe = getattr(proc, "exe", "") or ""
            if not name or name in getattr(daemon, "SHELL_NAMES", ()):
                continue
            if exe.startswith(system) and not name.lower().endswith(".exe"):
                continue
            names.add(name)
        return sorted(names, key=str.lower)

    def check_running(self):
        name = self.program.get_child().get_text().strip()
        daemon = self.tray.daemon
        if not name or not daemon or not hasattr(daemon, "is_running"):
            self.running.set_text("")
            return
        try:
            hit = daemon.is_running(name, {"exe": name})
        except Exception:
            hit = False
        self.running.set_text("Open right now" if hit else "Not open right now")

    def on_id_changed(self):
        value = self.app_id.get_text().strip()
        self.found_icon = None
        self.lookup_serial += 1
        if not value:
            self.id_info.set_text("")
        elif not APP_ID.fullmatch(value):
            self.id_info.set_text("An Application ID is only digits, 17 to 21 of them")
        else:
            self.id_info.set_text("Checking with Discord…")
            serial = self.lookup_serial
            threading.Thread(target=self.lookup, args=(value, serial), daemon=True).start()

    def lookup(self, value, serial):
        """Public application info: the name friends will see, and its icon."""
        url = f"https://discord.com/api/v9/applications/{value}/rpc"
        info, error = None, None
        try:
            import urllib.request
            request = urllib.request.Request(url, headers={"User-Agent": "discord-game-presence"})
            with urllib.request.urlopen(request, timeout=8) as reply:
                info = json.loads(reply.read(1 << 16))
        except Exception as exc:  # 404 for an unknown id, or no network
            error = exc
        GLib.idle_add(self.show_lookup, value, serial, info, error)

    def show_lookup(self, value, serial, info, error):
        if serial != self.lookup_serial:
            return False
        if isinstance(info, dict) and info.get("name"):
            self.id_info.set_text(f"Friends will see: Playing {info['name']}")
            if info.get("icon"):
                self.found_icon = (f"https://cdn.discordapp.com/app-icons/{value}/"
                                   f"{info['icon']}.png")
        elif getattr(error, "code", None) == 404:
            self.id_info.set_text("Discord does not know this Application ID")
        else:
            self.id_info.set_text("Could not check it now (offline?). It can still be saved.")
        return False

    def on_save(self):
        app_id = self.app_id.get_text().strip()
        if not APP_ID.fullmatch(app_id):
            self.id_info.set_text("Paste the Application ID first")
            return
        config = read_config()
        games = config.setdefault("games", {})
        if self.id_only:
            entry = games.setdefault(self.proc, {})
            entry.update(client_id=app_id, enabled=True)
            if self.found_icon and not entry.get("large_image"):
                entry["large_image"] = self.found_icon
            name = self.label or self.proc
        else:
            program = self.program.get_child().get_text().strip()
            if not program:
                self.running.set_text("Type or pick the program first")
                return
            details = self.details.get_text().strip() or program
            entry = {"client_id": app_id, "exe": program, "details": details,
                     "state": self.state.get_text().strip() or "Playing",
                     "large_text": details, "enabled": True}
            old = games.get(self.proc) if self.proc else None
            if isinstance(old, dict):
                entry = {**old, **entry}
            if self.found_icon and not entry.get("large_image"):
                entry["large_image"] = self.found_icon
            if self.proc and self.proc != program:
                games.pop(self.proc, None)
            games[program] = entry
            name = details
        entry["manual_client_id"] = app_id
        write_config(config)
        restart_daemon()
        notify(f"{name} saved. Discord will show it while it is open.")
        self.tray.config = read_config()
        self.tray.rebuild_menu()
        self.tray.refresh()
        self.destroy()


class Tray:
    current = None  # the running tray, for refresh_soon() after a restart

    def __init__(self):
        Tray.current = self
        self.daemon = load_daemon()
        self.config = read_config()
        self.detected = set()
        self.published = False  # detected came from the daemon, not a scan
        self.scanning = False
        self.menu_paused = False
        self.suggestions = []
        self.updating = False   # guards programmatic toggles
        self.release = None     # a newer release, once a check finds one
        self.update_busy = None  # "checking" or "installing"
        self.kind = None

        ICONS.mkdir(parents=True, exist_ok=True)
        self.current_icon = None
        self.indicator = AppIndicator3.Indicator.new(
            APP, "", AppIndicator3.IndicatorCategory.APPLICATION_STATUS)
        self.indicator.set_icon_theme_path(str(ICONS))
        self.indicator.set_status(AppIndicator3.IndicatorStatus.ACTIVE)
        self.indicator.set_title("Discord Presence")
        self.rebuild_menu()

        self.refresh()
        GLib.timeout_add_seconds(REFRESH_SECONDS, self.refresh)
        threading.Thread(target=self.rescan_suggestions, daemon=True).start()
        threading.Thread(target=self.find_kind, daemon=True).start()
        GLib.timeout_add_seconds(UPDATE_FIRST_CHECK, self.first_update_check)
        GLib.idle_add(self.announce_new_version)

    # ---------------------------------------------------------------- look
    def tray_prefs(self):
        return self.config.setdefault("tray", {})

    def shape(self):
        return self.tray_prefs().get("shape", "blob")

    def theme_icon(self):
        return self.tray_prefs().get("theme_icon")

    def color(self):
        color = self.tray_prefs().get("color", COLORS[0][1])
        return kde_accent() if color == ACCENT else color

    def icon_ref(self, active):
        """Render the current shape/color pair and return what to announce.

        The absolute file path, not a bare icon name: the tray host caches its
        icon-theme lookups, so a freshly written file under the theme path is
        not picked up and the icon would never change. A path is loaded
        straight from disk.
        """
        if self.theme_icon():        # an icon from the desktop theme instead
            return self.theme_icon()
        shape = self.shape()
        color = self.color() if active else IDLE_COLOR
        path = ICONS / f"{APP}-{shape}-{color.lstrip('#')}.svg"
        if not path.exists():
            body = SHAPE_SVG.get(shape, SHAPE_SVG["blob"]).format(color=color)
            path.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
                f'width="24" height="24">{body}</svg>')
        return str(path)

    def apply_icon(self, active):
        icon = self.icon_ref(active)
        if icon == getattr(self, "current_icon", None):
            return
        self.current_icon = icon
        self.indicator.set_icon_full(icon, "Discord Presence")

    # ---------------------------------------------------------------- menu
    def rebuild_menu(self):
        self.hidden_radios = []
        self.menu = self.build_menu()
        self.indicator.set_menu(self.menu)

    def build_menu(self):
        menu = Gtk.Menu()
        self.menu_paused = self.pause_until() is not None
        self.menu_games = self.games_snapshot()

        self.status_item = Gtk.MenuItem(label="Checking…")
        self.status_item.set_sensitive(False)
        menu.append(self.status_item)

        self.showing_item = Gtk.MenuItem(label="")
        self.showing_item.set_sensitive(False)
        menu.append(self.showing_item)

        self.discord_item = Gtk.MenuItem(label="Discord: checking…")
        self.discord_item.set_sensitive(False)
        menu.append(self.discord_item)
        self.discord_fix = Gtk.MenuItem(label="How to fix this")
        self.discord_fix.connect("activate", lambda *_: self.explain_discord())
        menu.append(self.discord_fix)
        self.discord_help = None

        if self.pause_until() is not None:
            resume = Gtk.MenuItem(label="▶  Resume presence")
            resume.connect("activate", lambda *_: self.resume())
            menu.append(resume)
        else:
            pause = Gtk.MenuItem(label="Pause presence")
            pause_menu = Gtk.Menu()
            for label, minutes in PAUSES:
                item = Gtk.MenuItem(label=label)
                item.connect("activate", lambda _i, m=minutes: self.pause_for(m))
                pause_menu.append(item)
            pause.set_submenu(pause_menu)
            menu.append(pause)

        if self.release or self.update_busy == "installing":
            menu.append(Gtk.SeparatorMenuItem())
            if self.update_busy == "installing":
                item = Gtk.MenuItem(label=f"Updating to {self.release['version']}…")
                item.set_sensitive(False)
            else:
                item = Gtk.MenuItem(label=f"⬆  Update to {self.release['version']}")
                item.connect("activate", lambda *_: self.start_update())
            menu.append(item)

        menu.append(Gtk.SeparatorMenuItem())

        apps = Gtk.MenuItem(label="Apps Discord can see")
        apps.set_submenu(self.build_apps_menu())
        menu.append(apps)

        details = Gtk.MenuItem(label="Presence details")
        details.set_submenu(self.build_presence_menu())
        menu.append(details)

        appearance = Gtk.MenuItem(label="Appearance")
        appearance.set_submenu(self.build_appearance_menu())
        menu.append(appearance)

        daemon = Gtk.MenuItem(label="Daemon")
        daemon.set_submenu(self.build_daemon_menu())
        menu.append(daemon)

        config = Gtk.MenuItem(label="Configuration")
        config.set_submenu(self.build_config_menu())
        menu.append(config)

        self.updates_item = Gtk.MenuItem(label="Updates")
        self.updates_item.set_submenu(self.build_updates_menu())
        menu.append(self.updates_item)

        report = Gtk.MenuItem(label="Report a problem")
        report_menu = Gtk.Menu()
        for label, handler in (
            ("Open an issue on GitHub (you review it first)", lambda *_: self.report_issue()),
            ("Copy the report (for GitLab or a chat)", lambda *_: self.copy_report()),
        ):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", handler)
            report_menu.append(item)
        report.set_submenu(report_menu)
        menu.append(report)

        menu.append(Gtk.SeparatorMenuItem())

        self.toggle_item = Gtk.MenuItem(label="Start")
        self.toggle_item.connect("activate", self.on_toggle_service)
        menu.append(self.toggle_item)

        restart = Gtk.MenuItem(label="Restart daemon")
        restart.connect("activate", self.on_restart)
        menu.append(restart)

        # apart from Restart daemon, so a slip of the mouse does not close the tray
        menu.append(Gtk.SeparatorMenuItem())
        quit_item = Gtk.MenuItem(label="Quit tray")
        quit_item.connect("activate", self.on_quit)
        menu.append(quit_item)

        menu.show_all()
        self.discord_fix.set_visible(False)
        return menu

    def on_quit(self, *_):
        # leaves a trace in the journal: "why did the tray close" has an answer
        print("tray: Quit tray clicked in the menu", file=sys.stderr, flush=True)
        Gtk.main_quit()

    # ------------------------------------------------------------ catalog
    def builtin_games(self):
        return dict(getattr(self.daemon, "GAMES", {})) if self.daemon else {}

    def catalog(self):
        """Everything the daemon knows plus everything the config added."""
        games = self.builtin_games()
        custom = set()
        for proc, game in (self.config.get("games") or {}).items():
            if not isinstance(game, dict):
                continue
            if proc in games:
                merged = {**games[proc], **game}
                if any(k in game for k in ("exe", "args", "cmdline", "match")):
                    merged.pop("running", None)  # same rule as the daemon
                games[proc] = merged
            else:
                games[proc] = {"large_text": proc, **game}
                custom.add(proc)
        entries = []
        for proc, game in games.items():
            label = game.get("label") or game.get("large_text") or proc
            entries.append((proc, label, game, proc in custom))
        entries.sort(key=lambda e: e[1].lower())
        return entries

    def app_enabled(self, proc, game):
        override = (self.config.get("games") or {}).get(proc, {})
        if "enabled" in override:
            return bool(override["enabled"])
        return bool(game.get("enabled", True)) and bool(game.get("client_id"))

    def build_apps_menu(self):
        menu = Gtk.Menu()
        self.app_items = {}

        for proc, label, game, custom in self.catalog():
            if self.needs_id(game):
                item = Gtk.MenuItem(label=f"{label}  (needs an Application ID)")
                item.connect("activate", lambda _i, p=proc, g=game, l=label:
                             self.open_app_window(p, g, id_only=True, label=l))
                item.set_tooltip_text("Create a Discord application for it, then paste "
                                      "its ID here")
                menu.append(item)
                continue
            item = Gtk.CheckMenuItem(label=label)
            item.set_active(self.app_enabled(proc, game))
            item.connect("toggled", self.on_app_toggled, proc)
            item.set_tooltip_text(f"process match: {proc}")
            menu.append(item)
            self.app_items[proc] = (item, label)

        menu.append(Gtk.SeparatorMenuItem())

        own = Gtk.MenuItem(label="Add your own app…")
        own.connect("activate", lambda *_: self.open_app_window())
        menu.append(own)

        edit = Gtk.MenuItem(label="Edit an app")
        edit.set_submenu(self.build_edit_menu())
        menu.append(edit)

        self.add_running_item = Gtk.MenuItem(label="Add a running app")
        self.add_running_item.set_submenu(self.build_add_menu())
        menu.append(self.add_running_item)

        remove = Gtk.MenuItem(label="Remove an app I added")
        remove.set_submenu(self.build_remove_menu())
        menu.append(remove)

        menu.append(Gtk.SeparatorMenuItem())
        for label, value in (("Enable all", True), ("Disable all", False)):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", self.on_set_all, value)
            menu.append(item)

        menu.show_all()
        return menu

    def build_add_menu(self):
        """Running apps that Discord's own catalog recognizes."""
        menu = Gtk.Menu()
        if not self.suggestions:
            empty = Gtk.MenuItem(label="Nothing new found while scanning")
            empty.set_sensitive(False)
            menu.append(empty)
        for found in self.suggestions:
            item = Gtk.MenuItem(label=f"{found['name']}  ({found['process']})")
            item.connect("activate", self.on_add_app, found)
            menu.append(item)

        menu.append(Gtk.SeparatorMenuItem())
        rescan = Gtk.MenuItem(label="Scan running apps again")
        rescan.connect("activate", lambda *_: threading.Thread(
            target=self.rescan_suggestions, daemon=True).start())
        menu.append(rescan)

        refresh = Gtk.MenuItem(label="Update Discord's game list")
        refresh.connect("activate", lambda *_: threading.Thread(
            target=self.rescan_suggestions, args=(True,), daemon=True).start())
        menu.append(refresh)

        menu.show_all()
        return menu

    def needs_id(self, game):
        return bool(game.get("needs_id")) and not game.get("client_id")

    def build_edit_menu(self):
        """Apps whose ID or text the window can change: the ones you added
        and the built-in entries that take your own Application ID."""
        menu = Gtk.Menu()
        found = False
        for proc, label, game, custom in self.catalog():
            if not (custom or (game.get("needs_id") and game.get("client_id"))):
                continue
            found = True
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda _i, p=proc, g=game, c=custom, l=label:
                         self.open_app_window(p, g, id_only=not c, label=l))
            menu.append(item)
        if not found:
            empty = Gtk.MenuItem(label="Nothing to edit yet")
            empty.set_sensitive(False)
            menu.append(empty)
        menu.show_all()
        return menu

    def open_app_window(self, proc=None, game=None, id_only=False, label=None):
        window = getattr(self, "app_window", None)
        if window is not None and window.get_visible():
            window.present()
            return
        entry = dict((self.config.get("games") or {}).get(proc) or {}) if proc else {}
        if game:
            entry = {**{k: v for k, v in game.items() if isinstance(v, (str, bool))}, **entry}
        self.app_window = AppWindow(self, proc, entry, id_only=id_only, label=label)

    def build_remove_menu(self):
        menu = Gtk.Menu()
        custom = [(proc, label) for proc, label, _game, is_custom in self.catalog()
                  if is_custom]
        if not custom:
            empty = Gtk.MenuItem(label="No apps added by you yet")
            empty.set_sensitive(False)
            menu.append(empty)
        for proc, label in custom:
            item = Gtk.MenuItem(label=label)
            item.connect("activate", self.on_remove_app, proc)
            menu.append(item)
        menu.show_all()
        return menu

    def build_presence_menu(self):
        """How much each app shows: one submenu per app, same keys as the
        daemon reads from the config."""
        menu = Gtk.Menu()
        hint = Gtk.MenuItem(label="What your friends see, per app")
        hint.set_sensitive(False)
        menu.append(hint)
        menu.append(Gtk.SeparatorMenuItem())
        for proc, label, game, _custom in self.catalog():
            if not self.app_enabled(proc, game):
                continue
            item = Gtk.MenuItem(label=label)
            item.set_submenu(self.build_app_detail_menu(proc, game))
            menu.append(item)
        menu.show_all()
        return menu

    def build_app_detail_menu(self, proc, game):
        menu = Gtk.Menu()
        level = game.get("detail") if game.get("detail") in {v for _l, v in DETAIL_CHOICES} \
            else "full"
        group = []
        for label, value in DETAIL_CHOICES:
            item = Gtk.RadioMenuItem(label=label, group=group[0] if group else None)
            group.append(item)
            item.set_active(value == level)
            item.connect("toggled", self.on_detail_level, proc, value)
            menu.append(item)

        menu.append(Gtk.SeparatorMenuItem())
        shown = self.presence_options(game)
        for label, name in SHOW_CHOICES:
            item = Gtk.CheckMenuItem(label=label)
            item.set_active(shown.get(name, True))
            item.set_sensitive(shown.get("text", True) or name == "time")
            item.connect("toggled", self.on_app_option, proc, f"show_{name}")
            menu.append(item)

        if proc in MEDIA_KEYS:
            menu.append(Gtk.SeparatorMenuItem())
            keep = Gtk.CheckMenuItem(label="Keep showing while paused")
            keep.set_active(self.media_option(game, "show_paused"))
            keep.connect("toggled", self.on_app_option, proc, "show_paused")
            menu.append(keep)

            after = Gtk.MenuItem(label="Hide paused media after")
            after_menu = Gtk.Menu()
            current = self.media_option(game, "pause_minutes")
            choices = sorted(set(PAUSE_MINUTES) | {current})
            group = []
            for minutes in choices:
                text = f"{minutes:g} minute" + ("" if minutes == 1 else "s")
                item = Gtk.RadioMenuItem(label=text, group=group[0] if group else None)
                group.append(item)
                item.set_active(minutes == current)
                item.connect("toggled", self.on_pause_minutes, proc, minutes)
                after_menu.append(item)
            after.set_submenu(after_menu)
            after.set_sensitive(self.media_option(game, "show_paused"))
            menu.append(after)

            if MEDIA_KEYS[proc]:
                for label, name in MEDIA_CHOICES:
                    if MEDIA_KEYS[proc] == "site" and name != "show_browsing":
                        continue
                    item = Gtk.CheckMenuItem(label=label)
                    item.set_active(self.media_option(game, name))
                    item.connect("toggled", self.on_app_option, proc, name)
                    menu.append(item)

        menu.append(Gtk.SeparatorMenuItem())
        reset = Gtk.MenuItem(label="Back to the defaults")
        reset.connect("activate", lambda *_: self.reset_app_options(proc))
        menu.append(reset)
        menu.show_all()
        return menu

    def presence_options(self, game):
        options = getattr(self.daemon, "presence_options", None)
        if not options:
            return {name: True for _label, name in SHOW_CHOICES}
        try:
            return options(game)
        except Exception:
            return {name: True for _label, name in SHOW_CHOICES}

    def media_option(self, game, name):
        defaults = getattr(self.daemon, "MEDIA_DEFAULTS", {})
        default = defaults.get(name, True if name.startswith("show_") else 5)
        value = game.get(name)
        if isinstance(default, bool):
            return value if isinstance(value, bool) else default
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
            return value
        return default

    def set_app_options(self, proc, change, message=None):
        self.config = read_config()
        entry = self.config.setdefault("games", {}).setdefault(proc, {})
        change(entry)
        write_config(self.config)
        reload_daemon(self.daemon)  # live, the presence stays up
        self.rebuild_menu()
        if message:
            notify(message)

    def on_detail_level(self, item, proc, level):
        if self.updating or not item.get_active():
            return

        def change(entry):
            entry["detail"] = level
            for _label, name in SHOW_CHOICES:  # the level decides again
                entry.pop(f"show_{name}", None)
        self.set_app_options(proc, change)

    def on_app_option(self, item, proc, key):
        if self.updating:
            return
        self.set_app_options(proc, lambda entry: entry.__setitem__(key, item.get_active()))

    def on_pause_minutes(self, item, proc, minutes):
        if self.updating or not item.get_active():
            return
        self.set_app_options(proc, lambda entry: entry.__setitem__("pause_minutes", minutes))

    def reset_app_options(self, proc):
        keys = (["detail", "pause_minutes", "show_paused", "browse_minutes"]
                + [f"show_{name}" for _label, name in SHOW_CHOICES]
                + [name for _label, name in MEDIA_CHOICES])

        def change(entry):
            for key in keys:
                entry.pop(key, None)
        self.set_app_options(proc, change, "Presence details back to the defaults.")

    # ------------------------------------------------------------- pause
    def pause_until(self):
        """None when not paused, 0 for "until I resume", else the epoch."""
        pause = self.config.get("pause")
        if not isinstance(pause, dict):
            return None
        until = pause.get("until")
        if until is None:
            return 0
        if isinstance(until, (int, float)) and until > time.time():
            return until
        return None

    def pause_for(self, minutes):
        self.config = read_config()
        until = None if minutes is None else int(time.time() + minutes * 60)
        self.config["pause"] = {"until": until}
        write_config(self.config)
        status = daemon_status(self.daemon)
        if status and status.get("paused"):
            reload_daemon(self.daemon)  # already waiting, only the end changes
        elif service_active():
            restart_daemon()  # it clears everything and waits out the pause
        notify("Presence paused " + ("until you resume it." if until is None else
                                     time.strftime("until %H:%M.", time.localtime(until))))
        self.rebuild_menu()
        self.refresh()

    def resume(self, quiet=False):
        self.config = read_config()
        had = self.config.pop("pause", None) is not None
        if had:
            write_config(self.config)
        status = daemon_status(self.daemon)
        if status and status.get("paused"):
            reload_daemon(self.daemon)  # wakes the waiting daemon right away
        elif service_active() and not status:
            restart_daemon()
        if not quiet:
            notify("Presence resumed.")
        self.rebuild_menu()
        self.refresh()

    def radio_leader(self):
        """A radio group whose first item is never shown.

        GTK always keeps one item of a group checked, the first by default.
        When no visible choice applies (a theme icon instead of a shape), that
        put a false check on the first item, and clicking it did nothing,
        since it was already "on".
        """
        leader = Gtk.RadioMenuItem(label="none")
        self.hidden_radios.append(leader)  # unparented: keep it alive
        return leader

    def build_appearance_menu(self):
        menu = Gtk.Menu()

        shapes = Gtk.MenuItem(label="Icon shape")
        shape_menu = Gtk.Menu()
        group = [self.radio_leader()]  # none checked while a theme icon is in use
        for label, shape in SHAPES:
            item = Gtk.RadioMenuItem(label=label, group=group[0] if group else None)
            group.append(item)
            item.set_active(not self.theme_icon() and shape == self.shape())
            item.connect("toggled", self.on_shape_chosen, shape)
            shape_menu.append(item)
        shapes.set_submenu(shape_menu)
        menu.append(shapes)

        themed = Gtk.MenuItem(label="Icon from desktop theme")
        theme_menu = Gtk.Menu()
        icon_theme = Gtk.IconTheme.get_default()
        group = [self.radio_leader()]  # none checked while a drawn shape is in use
        for label, name in THEME_ICONS:
            if not icon_theme.has_icon(name):
                continue
            item = Gtk.RadioMenuItem(label=label, group=group[0] if group else None)
            group.append(item)
            item.set_active(self.theme_icon() == name)
            item.connect("toggled", self.on_theme_icon_chosen, name)
            theme_menu.append(item)
        themed.set_submenu(theme_menu)
        menu.append(themed)

        colors = Gtk.MenuItem(label="Color")
        color_menu = Gtk.Menu()
        group = []
        accent = Gtk.RadioMenuItem(label=f"Match KDE accent  {kde_accent()}")
        group.append(accent)
        accent.set_active(self.tray_prefs().get("color") == ACCENT)
        accent.connect("toggled", self.on_color_chosen, ACCENT)
        color_menu.append(accent)
        color_menu.append(Gtk.SeparatorMenuItem())
        for label, value in COLORS:
            item = Gtk.RadioMenuItem(label=f"{label}  {value}", group=group[0])
            group.append(item)
            item.set_active(self.tray_prefs().get("color", COLORS[0][1]) == value)
            item.connect("toggled", self.on_color_chosen, value)
            color_menu.append(item)
        colors.set_submenu(color_menu)
        menu.append(colors)

        menu.show_all()
        return menu

    def build_daemon_menu(self):
        menu = Gtk.Menu()

        self.boot_item = Gtk.CheckMenuItem(label="Start at boot")
        self.boot_item.connect("toggled", self.on_boot_toggled)
        menu.append(self.boot_item)

        self.login_item = Gtk.CheckMenuItem(label="Start tray at login")
        self.login_item.connect("toggled", self.on_login_toggled)
        menu.append(self.login_item)

        menu.append(Gtk.SeparatorMenuItem())

        for label, handler in (
            ("Clear stuck presence", lambda *_: threading.Thread(
                target=self.clear_presence, daemon=True).start()),
            ("Reload catalog", lambda *_: self.on_reload_catalog()),
            ("View log", lambda *_: self.view_log()),
        ):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", handler)
            menu.append(item)

        menu.show_all()
        return menu

    def build_config_menu(self):
        menu = Gtk.Menu()
        path_item = Gtk.MenuItem(label=str(CONFIG))
        path_item.set_sensitive(False)
        menu.append(path_item)
        menu.append(Gtk.SeparatorMenuItem())
        for label, handler in (
            ("Open config file", lambda *_: self.open_config()),
            ("Open config folder", lambda *_: open_path(CONFIG.parent)),
            ("Copy config path", lambda *_: self.copy_config_path()),
            ("Project page", lambda *_: open_path(PROJECT_URL)),
        ):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", handler)
            menu.append(item)
        menu.show_all()
        return menu

    def build_updates_menu(self):
        menu = Gtk.Menu()
        kind = KIND_LABELS.get(self.kind, "checking…") if self.kind else "checking…"
        version = Gtk.MenuItem(label=f"Version {self.version()}  ·  {kind}")
        version.set_sensitive(False)
        menu.append(version)

        if self.update_busy == "checking":
            check = Gtk.MenuItem(label="Checking…")
            check.set_sensitive(False)
        else:
            check = Gtk.MenuItem(label="Check for updates now")
            check.connect("activate", lambda *_: self.check_updates(manual=True))
            check.set_sensitive(self.update_busy is None and self.can_update())
        menu.append(check)

        menu.append(Gtk.SeparatorMenuItem())
        group = []
        for label, mode in UPDATE_MODES:
            if mode == "auto" and self.kind and self.kind not in self.self_updating():
                label = "Install automatically (not for packages: needs your password)"
            item = Gtk.RadioMenuItem(label=label, group=group[0] if group else None)
            group.append(item)
            item.set_active(self.update_mode() == mode)
            if mode == "auto" and self.kind and self.kind not in self.self_updating():
                item.set_sensitive(False)
            item.connect("toggled", self.on_update_mode, mode)
            menu.append(item)

        menu.append(Gtk.SeparatorMenuItem())
        notes = Gtk.MenuItem(label="Release notes")
        notes.connect("activate", lambda *_: open_path(self.release_page()))
        menu.append(notes)

        menu.show_all()
        return menu

    # ------------------------------------------------------------- updates
    def version(self):
        return getattr(self.daemon, "VERSION", "?") if self.daemon else "?"

    def can_update(self):
        return bool(self.daemon) and hasattr(self.daemon, "latest_release")

    def self_updating(self):
        return getattr(self.daemon, "SELF_UPDATING", ("script", "appimage"))

    def release_page(self):
        if self.release:
            return self.release["page"]
        return getattr(self.daemon, "RELEASES_PAGE", PROJECT_URL + "/releases")

    def update_mode(self):
        mode = self.tray_prefs().get("updates", "notify")
        return mode if mode in {m for _label, m in UPDATE_MODES} else "notify"

    def on_update_mode(self, item, mode):
        if self.updating or not item.get_active():
            return
        self.config = read_config()
        self.config.setdefault("tray", {})["updates"] = mode
        write_config(self.config)
        if mode != "off" and self.release is None:
            self.check_updates()

    def find_kind(self):
        kind = "manual"
        if self.can_update():
            try:
                kind = self.daemon.install_kind(__file__)
            except Exception:
                pass
        GLib.idle_add(self.set_kind, kind)

    def set_kind(self, kind):
        self.kind = kind
        self.updates_item.set_submenu(self.build_updates_menu())
        return False

    def announce_new_version(self):
        """After an update, the new tray says so (once)."""
        version = self.version()
        self.config = read_config()
        prefs = self.config.setdefault("tray", {})
        before = prefs.get("version")
        if before != version and version != "?":
            prefs["version"] = version
            write_config(self.config)
            parse = getattr(self.daemon, "version_tuple", lambda _v: None)
            new, old = parse(version), parse(before) if before else None
            if new and old and new > old:
                ask(f"Discord Presence updated to {version}", f"You were on {before}.",
                    [("notes", "What's new")],
                    lambda _choice: open_path(self.release_page()))
        return False

    def first_update_check(self):
        self.check_updates()
        GLib.timeout_add_seconds(UPDATE_EVERY, self.timed_update_check)
        return False

    def timed_update_check(self):
        self.check_updates()
        return True

    def check_updates(self, manual=False):
        if self.update_busy or not self.can_update():
            return
        if not manual and self.update_mode() == "off":
            return
        self.update_busy = "checking"
        self.rebuild_menu()
        self.refresh()

        def work():
            try:
                release, error = self.daemon.latest_release(), None
            except Exception as problem:  # offline, rate limited, bad JSON
                release, error = None, problem
            GLib.idle_add(self.on_checked, release, error, manual)
        threading.Thread(target=work, daemon=True).start()

    def on_checked(self, release, error, manual):
        self.update_busy = None
        newer = release if release and self.daemon.is_newer(release, self.version()) else None
        self.release = newer
        self.rebuild_menu()
        self.refresh()
        if error is not None:
            if manual:
                notify(f"Could not check for updates: {error}")
            return False
        if not newer:
            if manual:
                notify(f"You are on the latest version ({self.version()}).")
            return False

        kind = self.kind or "manual"
        if self.update_mode() == "auto" and kind in self.self_updating():
            self.start_update()
            return False
        prefs = self.tray_prefs()
        if not manual and prefs.get("update_notified") == newer["version"]:
            return False  # already told about this one; the menu item stays
        self.config = read_config()
        self.config.setdefault("tray", {})["update_notified"] = newer["version"]
        write_config(self.config)

        body = release_summary(newer["notes"]) or newer["name"]
        actions = [("notes", "What's new")]
        if kind == "manual":
            body += "\nThis copy is not managed by the installer: get it from the release page."
        if kind != "manual":
            actions.insert(0, ("update", "Update now"))
        ask(f"Discord Presence {newer['version']} is out", body, actions,
            self.on_update_choice)
        return False

    def on_update_choice(self, choice):
        if choice == "update":
            self.start_update()
        elif choice == "notes":
            open_path(self.release_page())
        return False

    def start_update(self):
        release = self.release
        if not release or self.update_busy:
            return
        if (self.kind or "manual") == "manual":
            open_path(release["page"])
            return
        self.update_busy = "installing"
        self.rebuild_menu()

        def work():
            try:
                self.daemon.install_update(release, self.kind, __file__)
                error = None
            except Exception as problem:  # UpdateError says why; anything else too
                error = problem
            GLib.idle_add(self.on_updated, release, error)
        threading.Thread(target=work, daemon=True).start()

    def on_updated(self, release, error):
        if error is not None:
            self.update_busy = None
            self.rebuild_menu()
            ask("Discord Presence update failed", str(error),
                [("notes", "Open the release page")],
                lambda _choice: open_path(release["page"]),
                icon="dialog-error")
            return False
        # the new tray announces itself (announce_new_version), so just restart
        try:
            self.daemon.restart_services(tray=False)
        except Exception:
            pass
        self.restart_tray()
        return False

    def restart_tray(self):
        """Hand over to the new tray: through systemd when it started us."""
        unit = systemctl("show", "-p", "MainPID", "--value", TRAY_SERVICE).stdout.strip()
        if unit == str(os.getpid()):
            systemctl("--no-block", "restart", TRAY_SERVICE)
            return
        if os.environ.get("APPIMAGE"):
            os.execv(os.environ["APPIMAGE"], [os.environ["APPIMAGE"], "tray"])
        os.execv(sys.executable, [sys.executable, str(pathlib.Path(__file__).resolve())]
                 + sys.argv[1:])

    # ------------------------------------------------------------- actions
    def on_toggle_service(self, *_):
        if service_active():
            systemctl("--no-block", "stop", SERVICE)
        else:
            if self.pause_until() is not None:  # starting by hand ends a pause
                self.resume(quiet=True)
            systemctl("--no-block", "start", SERVICE)
        self.refresh()
        self.refresh_soon()

    def on_restart(self, *_):
        restart_daemon()
        notify("Daemon restarted.")
        self.refresh()

    def on_boot_toggled(self, item):
        if self.updating:
            return
        systemctl("enable" if item.get_active() else "disable", SERVICE)

    def on_login_toggled(self, item):
        if self.updating:
            return
        systemctl("enable" if item.get_active() else "disable", TRAY_SERVICE)

    def on_app_toggled(self, item, proc):
        if self.updating:
            return
        self.config = read_config()
        games = self.config.setdefault("games", {})
        games.setdefault(proc, {})["enabled"] = item.get_active()
        write_config(self.config)
        restart_daemon()
        name = self.app_items.get(proc, (None, proc))[1]
        notify(f"{name} {'enabled' if item.get_active() else 'disabled'}.")
        self.refresh()

    def on_set_all(self, _item, value):
        self.config = read_config()
        games = self.config.setdefault("games", {})
        for proc, _label, _game, _custom in self.catalog():
            games.setdefault(proc, {})["enabled"] = value
        write_config(self.config)
        restart_daemon()
        notify("All apps " + ("enabled." if value else "disabled."))
        self.refresh()

    def on_add_app(self, _item, found):
        self.config = read_config()
        games = self.config.setdefault("games", {})
        entry = {
            "client_id": found["client_id"],
            "catalog_client_id": found["client_id"],
            "details": found["name"],
            "state": "Playing",
            "large_text": found["name"],
            "enabled": True,
            # the exact executable, so a grep or an editor never counts
            "exe": found["process"],
        }
        if found.get("args"):
            entry["args"] = found["args"]
        if found.get("icon"):
            entry["large_image"] = ("https://cdn.discordapp.com/app-icons/"
                                    f"{found['client_id']}/{found['icon']}.png")
        games[found["process"]] = entry
        write_config(self.config)
        restart_daemon()
        notify(f"{found['name']} added.")
        self.suggestions = [s for s in self.suggestions
                            if s["client_id"] != found["client_id"]]
        self.rebuild_menu()
        self.refresh()

    def on_remove_app(self, _item, proc):
        self.config = read_config()
        (self.config.get("games") or {}).pop(proc, None)
        write_config(self.config)
        restart_daemon()
        notify("App removed.")
        self.rebuild_menu()
        self.refresh()

    def on_shape_chosen(self, item, shape):
        if self.updating or not item.get_active():
            return
        self.config = read_config()
        prefs = self.config.setdefault("tray", {})
        prefs["shape"] = shape
        prefs.pop("theme_icon", None)   # a drawn shape wins over a theme icon
        write_config(self.config)
        self.apply_icon(service_active())

    def on_theme_icon_chosen(self, item, name):
        if self.updating or not item.get_active():
            return
        self.config = read_config()
        self.config.setdefault("tray", {})["theme_icon"] = name
        write_config(self.config)
        self.apply_icon(service_active())

    def on_color_chosen(self, item, color):
        if self.updating or not item.get_active():
            return
        self.config = read_config()
        prefs = self.config.setdefault("tray", {})
        prefs["color"] = color
        prefs.pop("theme_icon", None)   # color only applies to drawn shapes
        write_config(self.config)
        self.apply_icon(service_active())

    def on_reload_catalog(self):
        self.daemon = load_daemon()
        self.config = read_config()
        self.rebuild_menu()
        self.refresh()
        notify("Catalog reloaded.")

    def clear_presence(self):
        """Ask Discord to drop every presence this project may have left."""
        if not self.daemon:
            return
        ids = {game.get("client_id") for game in self.builtin_games().values()}
        ids |= {game.get("client_id")
                for game in (self.config.get("games") or {}).values()}
        try:
            status = json.loads(self.daemon.status_path().read_text())
            targets = self.daemon.recorded_targets(status)
        except (AttributeError, OSError, ValueError, TypeError):
            targets = []
        recorded = {client for client, pid in targets}
        targets.extend((client, None) for client in ids if client and client not in recorded)
        for client_id, pid in targets:
            try:
                if pid is None:
                    self.daemon.clear_presence(client_id)
                else:
                    self.daemon.clear_presence(client_id, pid)
            except Exception:
                pass
        GLib.idle_add(notify, "Cleared any leftover presence.")

    def open_config(self):
        if not CONFIG.exists():  # a starting point beats an editor full of nothing
            write_config({"games": {}, "tray": self.tray_prefs()})
        open_path(CONFIG)

    def copy_config_path(self):
        for tool in (["wl-copy"], ["xclip", "-selection", "clipboard"]):
            if shutil.which(tool[0]):
                subprocess.run(tool, input=str(CONFIG), text=True)
                notify(f"Copied: {CONFIG}")
                return
        notify(str(CONFIG))

    def view_log(self):
        command = ["journalctl", "--user", "-u", SERVICE, "-f", "-n", "80"]
        for terminal in (["konsole", "-e"], ["gnome-terminal", "--"],
                         ["xfce4-terminal", "-e"], ["alacritty", "-e"],
                         ["kitty"], ["xterm", "-e"]):
            if shutil.which(terminal[0]):
                subprocess.Popen(terminal + command)
                return
        notify("No terminal found. Run: journalctl --user -u " + SERVICE)

    # ------------------------------------------------------------- refresh
    def rescan_suggestions(self, force=False):
        entries = self.catalog()
        known_ids = {game.get("client_id") for _p, _l, game, _c in entries}
        known_keys = {proc for proc, _l, _g, _c in entries}
        found = suggest_apps(self.daemon, known_ids, known_keys, refresh=force)
        GLib.idle_add(self.show_suggestions, found)

    def show_suggestions(self, found):
        if self.suggestions != found:
            self.suggestions = found
            self.add_running_item.set_submenu(self.build_add_menu())
        return False

    def games_snapshot(self):
        """The app settings the menu was drawn from, to notice hand edits."""
        return json.dumps(self.config.get("games"), sort_keys=True, default=str)

    def refresh(self):
        """Repaint status from systemd and from what the daemon says it is
        showing; only scan for open apps when the daemon cannot tell."""
        self.config = read_config()
        units = service_states()
        daemon_unit = units.get(SERVICE, {})
        tray_unit = units.get(TRAY_SERVICE, {})
        active = daemon_unit.get("ActiveState") == "active"
        paused = self.pause_until()
        if paused is None and "pause" in self.config:  # it ran out by itself
            self.config.pop("pause")
            write_config(self.config)
        if ((paused is not None) != self.menu_paused
                or self.games_snapshot() != self.menu_games):  # edited by hand
            self.rebuild_menu()

        self.updating = True
        if not active:
            status = "Daemon: stopped"
        elif paused is None:
            status = "Daemon: running"
        elif paused:
            status = time.strftime("Daemon: paused until %H:%M", time.localtime(paused))
        else:
            status = "Daemon: paused until you resume"
        self.status_item.set_label(status)
        self.toggle_item.set_label("Stop daemon" if active else "Start daemon")
        self.boot_item.set_active(daemon_unit.get("UnitFileState") == "enabled")
        self.login_item.set_active(tray_unit.get("UnitFileState") == "enabled")
        games = self.builtin_games()
        for proc, (item, _label) in getattr(self, "app_items", {}).items():
            item.set_active(self.app_enabled(proc, games.get(proc, {})))
        self.updating = False

        self.show_discord()
        self.apply_icon(active)
        reported = daemon_status(self.daemon) if active else None
        if reported is not None:
            self.show_detected(set(reported["showing"]), active, paused, True)
        elif not self.scanning:
            self.scanning = True
            threading.Thread(target=self.scan, args=(active, paused), daemon=True).start()
        return True  # keep the timer alive

    def show_discord(self):
        kind, text, help_text = discord_state(self.daemon)
        self.discord_item.set_label(text)
        self.discord_help = help_text
        self.discord_fix.set_visible(kind != "ok")

    def explain_discord(self):
        kind, text, help_text = discord_state(self.daemon)
        if kind == "ok":
            notify("Discord is open and taking Rich Presence.")
        else:
            notify(help_text or NO_CLIENT_HELP, title=text.strip("\u26a0 "))

    def report_text(self, markdown=True):
        """Version, system and the last log lines, cleaned (see clean_log)."""
        kind, discord_text, _help = discord_state(self.daemon)
        names = [label for _p, label, _g, _c in self.catalog()]
        names += [g.get("large_text") for _p, _l, g, _c in self.catalog()]
        try:
            raw = run("journalctl", "--user", "-u", SERVICE, "-n", "200", "-o", "cat",
                      "--no-pager", timeout=10).stdout.splitlines()
        except (OSError, subprocess.TimeoutExpired):
            raw = []
        lines = clean_log(raw, names)[-REPORT_LINES:]
        session = " ".join(filter(None, (os.environ.get("XDG_CURRENT_DESKTOP"),
                                          os.environ.get("XDG_SESSION_TYPE"))))
        environment = "\n".join([
            f"- Distro: {os_release()}",
            f"- Desktop: {session or 'unknown'}",
            f"- {discord_text.strip(chr(0x26a0) + ' ')}",
            f"- Install: {KIND_LABELS.get(self.kind, self.kind or 'unknown')}",
            f"- Python: {sys.version.split()[0]}",
            f"- Daemon: {'running' if service_active() else 'stopped'}",
        ])
        log = "\n".join(lines) or "(no log lines)"
        return self.version(), environment, log

    def report_issue(self):
        import urllib.parse
        version, environment, log = self.report_text()
        while True:
            query = urllib.parse.urlencode({"template": "bug_report.yml", "version": version,
                                            "environment": environment, "logs": log})
            if len(query) < 7000 or "\n" not in log:
                break
            log = log.split("\n", 1)[1]  # GitHub refuses very long links
        open_path(f"{ISSUE_URL}?{query}")
        notify("The issue opens in your browser with version, system and log filled in. "
               "Nothing is sent until you press Create.")

    def copy_report(self):
        version, environment, log = self.report_text()
        text = (f"Discord Presence {version}\n{environment}\n\nLast log lines:\n"
                f"```\n{log}\n```\n")
        for tool in (["wl-copy"], ["xclip", "-selection", "clipboard"]):
            if shutil.which(tool[0]):
                subprocess.run(tool, input=text, text=True)
                notify("Report copied. Titles, links and paths were left out.")
                return
        path = CACHE / "report.txt"
        path.write_text(text)
        open_path(path)

    def refresh_soon(self, seconds=2):
        """One more repaint once a non-blocking start/stop has settled."""
        GLib.timeout_add_seconds(seconds, lambda: self.refresh() and False)

    def scan(self, active, paused):
        """Which enabled apps are open right now (pgrep/MPRIS, so off the UI).
        Only for a daemon that is stopped or too old to report."""
        found = set()
        try:
            if self.daemon:
                for proc, _label, entry, _custom in self.catalog():
                    if not self.app_enabled(proc, entry):
                        continue
                    try:
                        if hasattr(self.daemon, "is_running"):
                            hit = self.daemon.is_running(proc, entry)
                        else:  # a 1.1 daemon next to a newer tray
                            hit = self.daemon.running(entry.get("running", proc))
                        if hit:
                            found.add(proc)
                    except Exception:
                        pass  # a detector may fail on its own; never take the tray down
        finally:
            GLib.idle_add(self.show_detected, found, active, paused, False)

    def show_detected(self, found, active, paused, published):
        self.scanning = self.scanning and published
        self.detected, self.published = found, published
        mark = "  •  showing" if published else "  •  open"
        for proc, (item, label) in self.app_items.items():
            item.set_label(f"{label}{mark if proc in found else ''}")
        labels = {proc: label for proc, (_item, label) in self.app_items.items()}
        names = sorted(labels.get(proc, proc) for proc in found)
        listed = ", ".join(names) if names else "nothing"
        if active and paused is not None:
            self.showing_item.set_label("Nothing is shown while paused")
            self.indicator.set_title("Discord Presence — paused")
        elif active:
            self.showing_item.set_label(f"Showing now: {listed}")
            self.indicator.set_title(f"Discord Presence — {listed}")
        else:  # open apps are not being published while the daemon is stopped
            self.showing_item.set_label(f"Open, but not published: {listed}")
            self.indicator.set_title("Discord Presence — stopped")
        return False


# ------------------------------------------------------------- KDE menu
# The packages ship a .desktop file; the script install (~/.local/bin) had
# none, so the tray never showed up in the application menu and, once closed
# with Quit, there was no way to open it again short of a terminal. The tray
# writes its own entry the first time it runs from a script install.
DATA_HOME = pathlib.Path(os.environ.get("XDG_DATA_HOME", HOME / ".local/share"))
MENU_ENTRY = DATA_HOME / "applications" / "discord-presence-tray.desktop"
MENU_ICON = DATA_HOME / "icons/hicolor/scalable/apps" / f"{APP}.svg"
SYSTEM_ENTRIES = [pathlib.Path(d) / "applications/discord-presence-tray.desktop"
                  for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
                  if d]


def menu_entry_text():
    return f"""[Desktop Entry]
Type=Application
Name=Discord Presence Tray
GenericName=Rich Presence control
Comment=Choose which apps Discord can see, and control the presence daemon
Exec=systemctl --user start {TRAY_SERVICE}
Icon={MENU_ICON}
Terminal=false
Categories=Utility;
Keywords=discord;presence;rich presence;tray;games;
StartupNotify=false
"""


def ensure_menu_entry(script=None):
    """Menu entry for a script install; packages already have their own.
    Returns the path written, or None when nothing had to be done."""
    script = pathlib.Path(script or sys.argv[0]).resolve()
    if script.parent != (HOME / ".local/bin").resolve():
        return None  # package, AppImage or a clone: not ours to add
    if any(path.exists() for path in SYSTEM_ENTRIES):
        return None
    text = menu_entry_text()
    try:
        if not MENU_ICON.exists():
            MENU_ICON.parent.mkdir(parents=True, exist_ok=True)
            MENU_ICON.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
                f'width="64" height="64">{SHAPE_SVG["blob"].format(color=COLORS[0][1])}</svg>')
        if MENU_ENTRY.exists() and MENU_ENTRY.read_text() == text:
            return None
        MENU_ENTRY.parent.mkdir(parents=True, exist_ok=True)
        tmp = MENU_ENTRY.with_suffix(".tmp")
        tmp.write_text(text)
        os.replace(tmp, MENU_ENTRY)
    except OSError:
        return None
    return MENU_ENTRY


_LOCK = []


def already_running():
    """True when another tray holds the lock (opened twice from the menu)."""
    import fcntl
    base = os.environ.get("XDG_RUNTIME_DIR") or str(CACHE)
    path = pathlib.Path(base) / APP / "tray.lock"
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        handle = open(path, "w")
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return False  # no place for a lock: better two icons than none
    _LOCK.append(handle)  # held until the process exits
    return False


def main():
    if already_running():
        print("the tray is already running", file=sys.stderr)
        return
    ensure_menu_entry()
    Tray()
    Gtk.main()


if __name__ == "__main__":
    main()
