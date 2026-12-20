"""
FIFA 11 Discord Rich Presence - taskbar utility (Windows)
Requires: pypresence, psutil, pillow  (tkinter ships with Python)
"""

# ---------------------------------------------------------------------------
# THEME - every UI setting lives here. Edit freely.
# ---------------------------------------------------------------------------
THEME = {
    # Window
    "window_title":   "FIFA 11 Rich Presence",
    "window_width":   460,      # pixels
    "window_height":  0,        # 0 = fit to content automatically
    "padding":        12,       # outer window padding
    "section_pad":    10,       # padding inside each bordered section
    "gap":            8,        # vertical gap between sections

    # Colors (solid, flat)
    "bg":             "#f0f0f0",   # window background
    "surface":        "#ffffff",   # input / section background
    "border":         "#bdbdbd",   # 1px borders
    "border_focus":   "#1f1f1f",   # 1px border of focused input
    "text":           "#1a1a1a",   # primary text
    "text_muted":     "#6b6b6b",   # captions / hints
    "button_bg":      "#2b2b2b",   # primary button
    "button_fg":      "#ffffff",
    "button_hover":   "#444444",
    "button2_bg":     "#ffffff",   # secondary button
    "button2_fg":     "#1a1a1a",
    "button2_hover":  "#e6e6e6",

    # Status indicator colors
    "status_ok":      "#2e7d32",   # Connected
    "status_wait":    "#b7791f",   # Waiting for FIFA 11
    "status_off":     "#a33a3a",   # Disconnected

    # Fonts (family, size)
    "font_family":    "Segoe UI",
    "font_size":      9,
    "font_size_small": 8,
    "font_size_title": 11,

    # App icon (generated with Pillow when no icon.ico is found)
    "icon_bg":        "#1f1f1f",
    "icon_fg":        "#ffffff",
    "icon_text":      "11",
}

# ---------------------------------------------------------------------------
# CONFIG - default Discord settings (config.json overrides these once saved)
# ---------------------------------------------------------------------------
CONFIG = {
    "CLIENT_ID":            "1583876640205967412",  # discord.com/developers/applications
    "LARGE_IMAGE_KEY":      "fifa11_logo",                  # asset name uploaded to your Discord app
    "LARGE_IMAGE_TEXT":     "FIFA 11",
    "SMALL_IMAGE_KEY":      "ball",
    "SMALL_IMAGE_TEXT":     "Playing",
    "DETAILS":              "Exhibition Match",
    "STATE":                "FC Barcelona vs Real Madrid",   # used when the scoreboard is off

    # Match scoreboard defaults (State line becomes e.g. "BAR 1-0 RMA, 1st Half")
    "HOME_TEAM":            "BAR",
    "AWAY_TEAM":            "RMA",
    "PERIODS":              ["Pre-Match", "1st Half", "Half Time", "2nd Half",
                             "Extra Time", "Penalties", "Full Time"],

    # Process names used by Auto-detect (case-insensitive).
    # FIFA 11 full game is fifa.exe. The demo executable names below are
    # best guesses - check Task Manager while the demo runs and edit if needed.
    "PROCESS_NAMES":        ["fifa.exe"],
    "DEMO_PROCESS_NAMES":   ["fifa11demo.exe", "fifa11_demo.exe", "fifa11-demo.exe", "fifa11demo_retail.exe"],

    "ICON_FILE":            "icon.ico",   # optional, placed next to the .exe
    "CONFIG_FILE":          "config.json",

    # Auto score (reads the game's memory, read-only). FIFA 11 has no public API,
    # so these addresses must be found once with Cheat Engine and then set either
    # here or (easier, no rebuild) under "memory" in config.json. Format:
    #   {"base_offset": "0x1A2B3C", "offsets": [], "size": 4}
    # value = read(...read(fifa.exe + base_offset) + offsets[0]...) + offsets[-1])
    "MEMORY": {
        "home_score": None,
        "away_score": None,
        # Optional: a value that is non-zero only while a match is being played.
        # When set, the presence shows "Main Menu" automatically outside matches.
        "in_match": None,
    },
}

import asyncio
import ctypes
import json
import os
import sys
import threading
import time
import tkinter as tk

import psutil
from PIL import Image, ImageDraw, ImageFont, ImageTk
from ctypes import wintypes

from pypresence import Presence


# ---------------------------------------------------------------------------
# Paths / settings persistence
# ---------------------------------------------------------------------------
def base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


CONFIG_PATH = os.path.join(base_dir(), CONFIG["CONFIG_FILE"])

DEFAULTS = {
    "client_id":        CONFIG["CLIENT_ID"],
    "details":          CONFIG["DETAILS"],
    "state":            CONFIG["STATE"],
    "large_image":      CONFIG["LARGE_IMAGE_KEY"],
    "large_text":       CONFIG["LARGE_IMAGE_TEXT"],
    "small_image":      CONFIG["SMALL_IMAGE_KEY"],
    "small_text":       CONFIG["SMALL_IMAGE_TEXT"],
    "match_mode":       True,
    "auto_score":       False,
    "auto_menu":        True,
    "simple_mode":      True,
    "home_team":        CONFIG["HOME_TEAM"],
    "away_team":        CONFIG["AWAY_TEAM"],
    "home_score":       "0",
    "away_score":       "0",
    "period":           "1st Half",
    "pen_home":         "0",
    "pen_away":         "0",
    "show_timer":       True,
    "auto_detect":      True,
    "include_demo":     True,
    "start_minimized":  False,
    "presence_enabled": True,
}


def load_settings():
    data = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            saved = json.load(f)
        for k in DEFAULTS:
            if k in saved:
                data[k] = saved[k]
    except (OSError, ValueError):
        pass
    # Always fully automatic: only show presence while FIFA 11 is running,
    # and show just "FIFA 11". Saved values for these are ignored.
    data.update({
        "auto_detect":      True,
        "include_demo":     True,
        "simple_mode":      True,
        "presence_enabled": True,
    })
    return data


def save_settings(data):
    out = dict(data)
    memory = {"home_score": None, "away_score": None, "in_match": None}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            old = json.load(f)
        if isinstance(old.get("memory"), dict):
            memory = old["memory"]
    except (OSError, ValueError):
        pass
    out["memory"] = memory
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2)
    except OSError:
        pass


def _to_int(v):
    return int(v, 0) if isinstance(v, str) else int(v)


def norm_spec(spec):
    if not isinstance(spec, dict):
        return None
    try:
        size = int(spec.get("size", 4))
        return {
            "base_offset": _to_int(spec["base_offset"]),
            "offsets": [_to_int(o) for o in spec.get("offsets", [])],
            "size": size if size in (1, 2, 4) else 4,
        }
    except (KeyError, ValueError, TypeError):
        return None


def load_memory_specs():
    merged = dict(CONFIG["MEMORY"])
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            saved = json.load(f)
        if isinstance(saved.get("memory"), dict):
            merged.update(saved["memory"])
    except (OSError, ValueError):
        pass
    return {k: norm_spec(merged.get(k)) for k in ("home_score", "away_score", "in_match")}


# ---------------------------------------------------------------------------
# Icon
# ---------------------------------------------------------------------------
def make_icon(size=64):
    path = os.path.join(base_dir(), CONFIG["ICON_FILE"])
    if os.path.isfile(path):
        try:
            return Image.open(path).convert("RGBA").resize((size, size))
        except Exception:
            pass
    img = Image.new("RGBA", (size, size), THEME["icon_bg"])
    d = ImageDraw.Draw(img)
    font = None
    for name in ("segoeuib.ttf", "arialbd.ttf", "arial.ttf"):
        try:
            font = ImageFont.truetype(name, int(size * 0.56))
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()
    text = THEME["icon_text"]
    box = d.textbbox((0, 0), text, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    d.text(((size - w) / 2 - box[0], (size - h) / 2 - box[1]), text,
           font=font, fill=THEME["icon_fg"])
    return img


# ---------------------------------------------------------------------------
# Game detection
# ---------------------------------------------------------------------------
def find_game(include_demo):
    names = {n.lower() for n in CONFIG["PROCESS_NAMES"]}
    if include_demo:
        names |= {n.lower() for n in CONFIG["DEMO_PROCESS_NAMES"]}
    try:
        for p in psutil.process_iter(["name", "create_time"]):
            n = (p.info.get("name") or "").lower()
            if n in names:
                return n, p.info.get("create_time"), p.pid
    except Exception:
        pass
    return None, None, None


# ---------------------------------------------------------------------------
# Read-only process memory access (Windows) for the optional auto score
# ---------------------------------------------------------------------------
_k32 = ctypes.WinDLL("kernel32", use_last_error=True) if os.name == "nt" else None


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("th32ModuleID", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD), ("GlblcntUsage", wintypes.DWORD),
                ("ProccntUsage", wintypes.DWORD), ("modBaseAddr", ctypes.c_void_p),
                ("modBaseSize", wintypes.DWORD), ("hModule", wintypes.HMODULE),
                ("szModule", ctypes.c_wchar * 256), ("szExePath", ctypes.c_wchar * 260)]


if _k32 is not None:
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.ReadProcessMemory.restype = wintypes.BOOL
    _k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.Module32FirstW.restype = wintypes.BOOL
    _k32.Module32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]


def _module_base(pid):
    snap = _k32.CreateToolhelp32Snapshot(0x18, pid)  # SNAPMODULE | SNAPMODULE32
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    try:
        entry = MODULEENTRY32W()
        entry.dwSize = ctypes.sizeof(MODULEENTRY32W)
        if _k32.Module32FirstW(snap, ctypes.byref(entry)):  # first module = the exe
            return entry.modBaseAddr
    finally:
        _k32.CloseHandle(snap)
    return None


class MemReader:
    def __init__(self, handle, base):
        self.handle = handle
        self.base = base

    @classmethod
    def open(cls, pid):
        if _k32 is None:
            return None
        try:
            handle = _k32.OpenProcess(0x0010 | 0x0400, False, pid)  # VM_READ | QUERY_INFO
            if not handle:
                return None
            base = _module_base(pid)
            if not base:
                _k32.CloseHandle(handle)
                return None
            return cls(handle, base)
        except Exception:
            return None

    def close(self):
        try:
            _k32.CloseHandle(self.handle)
        except Exception:
            pass

    def _read(self, addr, size):
        if addr < 0x10000:
            return None
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        ok = _k32.ReadProcessMemory(self.handle, ctypes.c_void_p(addr), buf, size,
                                    ctypes.byref(got))
        return buf.raw if ok and got.value == size else None

    def read_spec(self, spec):
        # FIFA 11 is a 32-bit process, so pointers are 4 bytes.
        addr = self.base + spec["base_offset"]
        for off in spec["offsets"]:
            raw = self._read(addr, 4)
            if raw is None:
                return None
            addr = int.from_bytes(raw, "little") + off
        raw = self._read(addr, spec["size"])
        return None if raw is None else int.from_bytes(raw, "little")


def clean(text, limit=128):
    """Discord rejects strings shorter than 2 chars, so drop them."""
    text = (text or "").strip()
    if len(text) < 2:
        return None
    return text[:limit]


def to_score(value):
    try:
        return max(0, min(99, int(str(value).strip())))
    except ValueError:
        return 0


def build_state(s):
    # e.g. "BAR 1-0 RMA, 1st Half" / "BAR 1-0 RMA, Extra Time" / "BAR 1-1 RMA, Penalties (4-3)"
    home = (s["home_team"] or "").strip().upper()[:6] or "HOME"
    away = (s["away_team"] or "").strip().upper()[:6] or "AWAY"
    text = f"{home} {to_score(s['home_score'])}-{to_score(s['away_score'])} {away}"
    period = (s["period"] or "").strip()
    if period == "Penalties":
        text += f", Penalties ({to_score(s['pen_home'])}-{to_score(s['pen_away'])})"
    elif period:
        text += f", {period}"
    return text


# ---------------------------------------------------------------------------
# Background RPC worker
# ---------------------------------------------------------------------------
class RPCWorker(threading.Thread):
    def __init__(self, settings, enabled):
        super().__init__(daemon=True)
        self.lock = threading.Lock()
        self.settings = dict(settings)
        self.enabled = enabled
        self.stop_event = threading.Event()
        self.dirty = threading.Event()
        self.status = "Disconnected"
        self.detail = ""
        self.live_score = None
        self.score_note = ""

    def set_settings(self, settings):
        with self.lock:
            self.settings = dict(settings)
        self.dirty.set()

    def set_enabled(self, value):
        self.enabled = value
        self.dirty.set()

    def shutdown(self):
        self.stop_event.set()
        self.dirty.set()
        self.join(timeout=3)

    def run(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        rpc = None
        rpc_client = None
        start_ts = None
        last_push = 0.0
        last_try = 0.0
        specs = load_memory_specs()
        mem = None
        mem_pid = None

        def close_rpc():
            nonlocal rpc, rpc_client
            if rpc is not None:
                try:
                    rpc.clear()
                except Exception:
                    pass
                try:
                    rpc.close()
                except Exception:
                    pass
            rpc = None
            rpc_client = None

        while not self.stop_event.is_set():
            with self.lock:
                s = dict(self.settings)
            enabled = self.enabled
            force = self.dirty.is_set()
            self.dirty.clear()

            if force:
                specs = load_memory_specs()

            proc_name, ctime, pid = None, None, None
            if s["auto_detect"] or s["auto_score"]:
                proc_name, ctime, pid = find_game(s["include_demo"])
            running = (proc_name is not None) if s["auto_detect"] else True

            now = time.time()
            active = enabled and running

            # Optional: read the score straight from the game's memory
            self.score_note = ""
            in_match = None
            if s["auto_score"] and active:
                if pid != mem_pid:
                    if mem is not None:
                        mem.close()
                    mem = MemReader.open(pid) if pid else None
                    mem_pid = pid
                if mem is not None and specs.get("in_match"):
                    v = mem.read_spec(specs["in_match"])
                    in_match = None if v is None else bool(v)
                if not (specs.get("home_score") and specs.get("away_score")):
                    self.score_note = "Auto score: addresses not set"
                elif mem is None:
                    self.score_note = "Auto score: cannot open game"
                else:
                    h = mem.read_spec(specs["home_score"])
                    a = mem.read_spec(specs["away_score"])
                    if h is None or a is None or not (0 <= h <= 99 and 0 <= a <= 99):
                        self.score_note = "Auto score: read failed"
                    else:
                        s["home_score"], s["away_score"] = str(h), str(a)
                        self.score_note = "Auto score: on"
                        if (h, a) != self.live_score:
                            self.live_score = (h, a)
                            force = True
            else:
                self.live_score = None

            if not active:
                close_rpc()
                if not enabled:
                    self.status, self.detail = "Disconnected", "Presence is off"
                else:
                    self.status, self.detail = "Waiting for FIFA 11", "Looking for fifa.exe"
            else:
                client_id = str(s["client_id"]).strip()
                if rpc is not None and rpc_client != client_id:
                    close_rpc()

                if rpc is None and now - last_try >= 5:
                    last_try = now
                    if not client_id.isdigit():
                        self.status, self.detail = "Disconnected", "Set a valid Client ID"
                    else:
                        try:
                            rpc = Presence(client_id, loop=loop)
                            rpc.connect()
                            rpc_client = client_id
                            start_ts = int(ctime) if ctime else int(now)
                            force = True
                        except Exception:
                            rpc = None
                            self.status, self.detail = "Disconnected", "Discord is not running"

                if rpc is not None:
                    if force or now - last_push >= 15:
                        details_text = s["details"]
                        state_text = build_state(s) if s["match_mode"] else s["state"]
                        if s["auto_menu"] and in_match is False:
                            details_text, state_text = "Main Menu", "Browsing menus"
                        if s["simple_mode"]:
                            details_text, state_text = "FIFA 11", None
                        kwargs = {
                            "details":     clean(details_text),
                            "state":       clean(state_text),
                            "large_image": clean(s["large_image"]),
                            "large_text":  clean(s["large_text"]),
                            "small_image": clean(s["small_image"]),
                            "small_text":  clean(s["small_text"]),
                            "start":       start_ts if s["show_timer"] else None,
                        }
                        kwargs = {k: v for k, v in kwargs.items() if v is not None}
                        if not kwargs:
                            kwargs = {"details": "FIFA 11"}
                        try:
                            rpc.update(**kwargs)
                            last_push = now
                            self.status = "Connected"
                            self.detail = (proc_name or "Manual mode") + (
                                f" | {self.score_note}" if self.score_note else "")
                        except Exception:
                            close_rpc()
                            self.status, self.detail = "Disconnected", "Lost connection to Discord"
                    elif self.status != "Connected":
                        self.status = "Connected"

            self.dirty.wait(timeout=1.0 if s["auto_score"] else 1.5)

        close_rpc()
        if mem is not None:
            mem.close()
        try:
            loop.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------
class App:
    def __init__(self):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

        self.settings = load_settings()
        self._debounce = None
        self._quitting = False
        self._last_live = None

        self.worker = RPCWorker(self.settings, self.settings["presence_enabled"])

        self.root = tk.Tk()
        self.root.title(THEME["window_title"])
        self.root.configure(bg=THEME["bg"])
        self.root.resizable(False, False)

        self.font = (THEME["font_family"], THEME["font_size"])
        self.font_small = (THEME["font_family"], THEME["font_size_small"])
        self.font_bold = (THEME["font_family"], THEME["font_size"], "bold")
        self.font_title = (THEME["font_family"], THEME["font_size_title"], "bold")

        self.icon_image = make_icon(64)
        try:
            self._tk_icon = ImageTk.PhotoImage(self.icon_image.resize((32, 32)))
            self.root.iconphoto(True, self._tk_icon)
        except Exception:
            pass

        self.vars = {}
        self.build_ui()
        self.root.update_idletasks()
        h = THEME["window_height"] or self.root.winfo_reqheight()
        self.root.geometry(f"{THEME['window_width']}x{h}")

        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        self.worker.start()

        for var in self.vars.values():
            var.trace_add("write", self.on_change)

        if self.settings["start_minimized"]:
            self.root.after(100, self.root.iconify)  # stays on the taskbar

        self.poll()

    # ---- widgets -----------------------------------------------------------
    def section(self, title):
        outer = tk.Frame(self.body, bg=THEME["surface"],
                         highlightthickness=1, highlightbackground=THEME["border"])
        outer.pack(fill="x", pady=(0, THEME["gap"]))
        inner = tk.Frame(outer, bg=THEME["surface"])
        inner.pack(fill="x", padx=THEME["section_pad"], pady=THEME["section_pad"])
        tk.Label(inner, text=title.upper(), bg=THEME["surface"], fg=THEME["text_muted"],
                 font=self.font_small, anchor="w").grid(row=0, column=0, columnspan=2,
                                                        sticky="w", pady=(0, 6))
        inner.columnconfigure(0, weight=1, uniform="c")
        inner.columnconfigure(1, weight=1, uniform="c")
        return inner

    def make_var(self, key):
        v = self.vars.get(key)
        if v is None:
            if isinstance(DEFAULTS[key], bool):
                v = tk.BooleanVar(value=bool(self.settings[key]))
            else:
                v = tk.StringVar(value=str(self.settings[key]))
            self.vars[key] = v
        return v

    def entry(self, parent, label, key, row, col=0, colspan=2):
        pad_r = 6 if (colspan == 1 and col == 0) else 0
        pad_l = 6 if (colspan == 1 and col == 1) else 0
        tk.Label(parent, text=label, bg=THEME["surface"], fg=THEME["text"],
                 font=self.font, anchor="w").grid(row=row, column=col, columnspan=colspan,
                                                  sticky="w", padx=(pad_l, pad_r))
        e = tk.Entry(parent, textvariable=self.make_var(key), font=self.font,
                     relief="flat", bd=0, bg=THEME["surface"], fg=THEME["text"],
                     insertbackground=THEME["text"],
                     highlightthickness=1, highlightbackground=THEME["border"],
                     highlightcolor=THEME["border_focus"])
        e.grid(row=row + 1, column=col, columnspan=colspan, sticky="ew",
               padx=(pad_l, pad_r), pady=(2, 8), ipady=4)

    def check(self, parent, text, key, row):
        tk.Checkbutton(parent, text=text, variable=self.make_var(key), font=self.font,
                       bg=THEME["surface"], fg=THEME["text"], activebackground=THEME["surface"],
                       activeforeground=THEME["text"], selectcolor=THEME["surface"],
                       bd=0, highlightthickness=0, anchor="w").grid(
            row=row, column=0, columnspan=2, sticky="w")

    def radio(self, parent, text, value, row):
        tk.Radiobutton(parent, text=text, value=value, variable=self.make_var("auto_detect"),
                       font=self.font, bg=THEME["surface"], fg=THEME["text"],
                       activebackground=THEME["surface"], activeforeground=THEME["text"],
                       selectcolor=THEME["surface"], bd=0, highlightthickness=0,
                       anchor="w").grid(row=row, column=0, columnspan=2, sticky="w")

    def entry_kwargs(self, **extra):
        kw = dict(font=self.font, relief="flat", bd=0, bg=THEME["surface"], fg=THEME["text"],
                  insertbackground=THEME["text"], highlightthickness=1,
                  highlightbackground=THEME["border"], highlightcolor=THEME["border_focus"])
        kw.update(extra)
        return kw

    def score_controls(self, frame, var):
        tk.Entry(frame, textvariable=var, width=3, justify="center",
                 **self.entry_kwargs()).pack(side="left", ipady=4, padx=(6, 0))

        def step(delta):
            self.vars_set(var, to_score(var.get()) + delta)

        minus = self.button(frame, "-", lambda: step(-1), False)
        minus.configure(width=2)
        minus.pack(side="left", fill="y", padx=(4, 0))
        plus = self.button(frame, "+", lambda: step(1), False)
        plus.configure(width=2)
        plus.pack(side="left", fill="y", padx=(4, 0))

    @staticmethod
    def vars_set(var, value):
        var.set(str(max(0, min(99, value))))

    def side(self, parent, label, team_key, score_key, row, col):
        pad_r = 6 if col == 0 else 0
        pad_l = 6 if col == 1 else 0
        tk.Label(parent, text=label, bg=THEME["surface"], fg=THEME["text"],
                 font=self.font, anchor="w").grid(row=row, column=col, sticky="w",
                                                  padx=(pad_l, pad_r))
        fr = tk.Frame(parent, bg=THEME["surface"])
        fr.grid(row=row + 1, column=col, sticky="ew", padx=(pad_l, pad_r), pady=(2, 8))
        tk.Entry(fr, textvariable=self.make_var(team_key), width=6,
                 **self.entry_kwargs()).pack(side="left", ipady=4)
        self.score_controls(fr, self.make_var(score_key))

    def stepper(self, parent, label, key, row, col):
        pad_r = 6 if col == 0 else 0
        pad_l = 6 if col == 1 else 0
        lab = tk.Label(parent, text=label, bg=THEME["surface"], fg=THEME["text"],
                       font=self.font, anchor="w")
        lab.grid(row=row, column=col, sticky="w", padx=(pad_l, pad_r))
        fr = tk.Frame(parent, bg=THEME["surface"])
        fr.grid(row=row + 1, column=col, sticky="w", padx=(pad_l, pad_r), pady=(2, 8))
        self.score_controls(fr, self.make_var(key))
        return [lab, fr]

    def period_menu(self, parent):
        om = tk.OptionMenu(parent, self.make_var("period"), *CONFIG["PERIODS"])
        om.configure(font=self.font, relief="flat", bd=0, bg=THEME["surface"],
                     fg=THEME["text"], activebackground=THEME["button2_hover"],
                     activeforeground=THEME["text"], highlightthickness=1,
                     highlightbackground=THEME["border"], anchor="w")
        om["menu"].configure(font=self.font, bg=THEME["surface"], fg=THEME["text"],
                             activebackground=THEME["button_bg"],
                             activeforeground=THEME["button_fg"], bd=0, relief="flat")
        return om

    def next_period(self):
        periods = CONFIG["PERIODS"]
        cur = self.vars["period"].get()
        idx = periods.index(cur) if cur in periods else -1
        self.vars["period"].set(periods[(idx + 1) % len(periods)])

    def refresh_pens(self, *_):
        show = self.vars["period"].get() == "Penalties"
        for w in self.pen_widgets:
            if show:
                w.grid()
            else:
                w.grid_remove()
        self.fit_height()

    def fit_height(self):
        self.root.update_idletasks()
        h = THEME["window_height"] or self.root.winfo_reqheight()
        self.root.geometry(f"{THEME['window_width']}x{h}")

    def button(self, parent, text, command, primary):
        bg = THEME["button_bg"] if primary else THEME["button2_bg"]
        fg = THEME["button_fg"] if primary else THEME["button2_fg"]
        hover = THEME["button_hover"] if primary else THEME["button2_hover"]
        b = tk.Button(parent, text=text, command=command, font=self.font,
                      bg=bg, fg=fg, activebackground=hover, activeforeground=fg,
                      relief="flat", bd=0, cursor="hand2",
                      highlightthickness=1,
                      highlightbackground=THEME["button_bg"] if primary else THEME["border"])
        b.bind("<Enter>", lambda e: b.configure(bg=hover))
        b.bind("<Leave>", lambda e: b.configure(bg=bg))
        return b

    def build_ui(self):
        self.body = tk.Frame(self.root, bg=THEME["bg"])
        self.body.pack(fill="both", expand=True, padx=THEME["padding"], pady=THEME["padding"])

        tk.Label(self.body, text=THEME["window_title"], bg=THEME["bg"], fg=THEME["text"],
                 font=self.font_title, anchor="w").pack(fill="x", pady=(0, THEME["gap"]))

        # Status
        st = tk.Frame(self.body, bg=THEME["surface"],
                      highlightthickness=1, highlightbackground=THEME["border"])
        st.pack(fill="x", pady=(0, THEME["gap"]))
        row = tk.Frame(st, bg=THEME["surface"])
        row.pack(fill="x", padx=THEME["section_pad"], pady=THEME["section_pad"])
        self.dot = tk.Canvas(row, width=10, height=10, bg=THEME["surface"], highlightthickness=0)
        self.dot.pack(side="left", padx=(0, 8))
        self.dot_shape = self.dot.create_rectangle(0, 0, 10, 10, fill=THEME["status_off"], width=0)
        self.status_label = tk.Label(row, text="Disconnected", bg=THEME["surface"],
                                     fg=THEME["text"], font=self.font_bold)
        self.status_label.pack(side="left")
        self.detail_label = tk.Label(row, text="", bg=THEME["surface"],
                                     fg=THEME["text_muted"], font=self.font_small)
        self.detail_label.pack(side="right")

        # Connection
        s = self.section("Connection")
        self.entry(s, "Discord Application (Client) ID", "client_id", 1)
        self.radio(s, "Auto-detect FIFA 11", True, 3)
        self.radio(s, "Manual Always On", False, 4)
        tk.Frame(s, bg=THEME["surface"], height=4).grid(row=5, column=0)
        self.check(s, "Include FIFA 11 Demo in detection", "include_demo", 6)

        # Text
        s = self.section("Presence text")
        self.entry(s, "Details", "details", 1)
        self.entry(s, "State (used when scoreboard is off)", "state", 3)

        # Match scoreboard
        s = self.section("Match scoreboard")
        self.check(s, "Use scoreboard for State", "match_mode", 1)
        self.side(s, "Home team / score", "home_team", "home_score", 2, 0)
        self.side(s, "Away team / score", "away_team", "away_score", 2, 1)
        tk.Label(s, text="Period", bg=THEME["surface"], fg=THEME["text"],
                 font=self.font, anchor="w").grid(row=4, column=0, columnspan=2, sticky="w")
        pf = tk.Frame(s, bg=THEME["surface"])
        pf.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(2, 8))
        pf.columnconfigure(0, weight=1)
        self.period_menu(pf).grid(row=0, column=0, sticky="ew", ipady=2)
        self.button(pf, "Next period", self.next_period, False).grid(
            row=0, column=1, padx=(6, 0), ipady=2)
        self.pen_widgets = []
        self.pen_widgets += self.stepper(s, "Penalties (home)", "pen_home", 6, 0)
        self.pen_widgets += self.stepper(s, "Penalties (away)", "pen_away", 6, 1)
        self.vars["period"].trace_add("write", self.refresh_pens)
        self.refresh_pens()

        # Images
        s = self.section("Images")
        self.entry(s, "Large image key", "large_image", 1, col=0, colspan=1)
        self.entry(s, "Large hover text", "large_text", 1, col=1, colspan=1)
        self.entry(s, "Small image key", "small_image", 3, col=0, colspan=1)
        self.entry(s, "Small hover text", "small_text", 3, col=1, colspan=1)

        # Options
        s = self.section("Options")
        self.check(s, "Show Playtime Timer", "show_timer", 1)
        self.check(s, "Start Minimized", "start_minimized", 2)
        self.check(s, "Auto-read score from game memory", "auto_score", 3)
        self.check(s, "Show Main Menu automatically (needs menu address)", "auto_menu", 4)
        self.check(s, "Show only 'FIFA 11' on Discord", "simple_mode", 5)

        # Buttons
        bar = tk.Frame(self.body, bg=THEME["bg"])
        bar.pack(fill="x")
        bar.columnconfigure(0, weight=3, uniform="b")
        bar.columnconfigure(1, weight=2, uniform="b")
        self.button(bar, "Connect / Update Presence", self.connect_clicked, True).grid(
            row=0, column=0, sticky="ew", ipady=5, padx=(0, 4))
        self.button(bar, "Disconnect", self.disconnect_clicked, False).grid(
            row=0, column=1, sticky="ew", ipady=5, padx=(4, 0))
        self.button(self.body, "Quit", self.quit, False).pack(fill="x", pady=(8, 0), ipady=4)

    # ---- settings ---------------------------------------------------------
    def collect(self):
        data = {k: v.get() for k, v in self.vars.items()}
        data["presence_enabled"] = self.worker.enabled
        return data

    def apply(self):
        data = self.collect()
        self.settings = data
        save_settings(data)
        self.worker.set_settings(data)

    def on_change(self, *_):
        if self._debounce is not None:
            self.root.after_cancel(self._debounce)
        self._debounce = self.root.after(500, self.apply)

    def connect_clicked(self):
        self.worker.set_enabled(True)
        self.apply()

    def disconnect_clicked(self):
        self.worker.set_enabled(False)
        self.apply()

    # ---- window -----------------------------------------------------------
    # Minimize sends the window to the taskbar. Closing (X) or Quit exits the app.
    def quit(self):
        if self._quitting:
            return
        self._quitting = True
        try:
            self.apply()
        except Exception:
            pass
        self.worker.shutdown()
        self.root.destroy()

    def poll(self):
        if self._quitting:
            return

        live = self.worker.live_score
        if live and live != self._last_live:
            self._last_live = live
            self.vars["home_score"].set(str(live[0]))
            self.vars["away_score"].set(str(live[1]))
        elif live is None:
            self._last_live = None

        status = self.worker.status
        color = {"Connected": THEME["status_ok"],
                 "Waiting for FIFA 11": THEME["status_wait"]}.get(status, THEME["status_off"])
        self.status_label.configure(text=status)
        self.detail_label.configure(text=self.worker.detail)
        self.dot.itemconfigure(self.dot_shape, fill=color)
        self.root.after(250, self.poll)

    def run(self):
        self.root.mainloop()
        sys.exit(0)


if __name__ == "__main__":
    App().run()
