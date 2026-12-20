"""
Slay Tracker - live 5v5 slay counter for Roblox (Windows)
by eyesore  -  https://github.com/hereyesore/baddies-counter

How it works:
  1. Before the match, type each team's names in the setup window.
  2. Pick the part of the screen where the in-game leaderboard is.
  3. Press Start with the leaderboard open. It notes everyone's lifetime slays
     as the starting point and counts the slays gained this match.
     After that you can close the leaderboard: each time you open it,
     the scoreboard catches up (nothing is missed, since totals only go up).
     Use + / - on the scoreboard to resize it, and ▾ to hide the player list.
  4. Fullscreen: Ctrl+Shift+H hides/shows it, Ctrl+Shift+L locks it so your
     clicks go through to the game. More hotkeys are listed in setup.

It only takes screenshots of the leaderboard area. It never touches Roblox.

Needs:  Python 3, Tesseract OCR for Windows, and
        py -m pip install mss pillow pytesseract
"""

import ctypes
import json
import os
import queue
import re
import sys
import threading
import time
from difflib import SequenceMatcher
import tkinter as tk
from tkinter import messagebox
from tkinter import font as tkfont

# Keep Tesseract on a single CPU core so it never competes with Roblox.
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

APP_DIR = os.path.dirname(os.path.abspath(__file__))


def _relaunch_without_console():
    """Double-clicking a .py file opens a black console window, and closing it
    kills the tracker. So: restart with pythonw (no console) and let the console close.
    Run with --console to keep the window (useful for seeing errors)."""
    if sys.platform != "win32" or "--console" in sys.argv:
        return
    exe = sys.executable or ""
    if not exe.lower().endswith("python.exe"):
        return                      # already running without a console
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if not os.path.exists(pyw):
        return
    try:
        import subprocess
        DETACHED_PROCESS, NEW_GROUP = 0x00000008, 0x00000200
        subprocess.Popen([pyw, os.path.abspath(__file__)] + sys.argv[1:], cwd=APP_DIR,
                         creationflags=DETACHED_PROCESS | NEW_GROUP, close_fds=True)
    except Exception:
        return                      # couldn't relaunch: just keep running here
    sys.exit(0)


_relaunch_without_console()

ERROR_LOG = os.path.join(APP_DIR, "slay_tracker_error.log")


def _report_error(exc_type, exc, tb):
    """Without a console, crashes would be invisible: log them and show a message."""
    import traceback
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("\n--- %Y-%m-%d %H:%M:%S ---\n") + text)
    except Exception:
        pass
    try:
        messagebox.showerror("Slay Tracker - error",
                             f"Something went wrong:\n\n{exc}\n\nDetails were saved to\n{ERROR_LOG}")
    except Exception:
        pass


sys.excepthook = _report_error

try:
    import mss
    from PIL import Image, ImageChops, ImageOps, ImageTk
    import pytesseract
except ImportError:
    _r = tk.Tk()
    _r.withdraw()
    messagebox.showerror(
        "Slay Tracker - missing pieces",
        "Some parts aren't installed yet.\n\n"
        "Open Command Prompt and run:\n\n"
        "py -m pip install mss pillow pytesseract",
    )
    sys.exit(1)


_MSS = getattr(mss, "MSS", None) or mss.mss   # newer mss renamed the class


# ----------------------------------------------------------------------------
# Windows settings: correct screen coordinates + low priority
# ----------------------------------------------------------------------------
if sys.platform == "win32":
    try:
        # Makes screen coordinates match real pixels on scaled displays (125%, 150%...)
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        # BELOW_NORMAL priority: Windows always gives Roblox the CPU first.
        # Tesseract (started by this program) inherits this priority too.
        BELOW_NORMAL = 0x00004000
        k32 = ctypes.windll.kernel32
        k32.SetPriorityClass(k32.GetCurrentProcess(), BELOW_NORMAL)
    except Exception:
        pass

    for _p in (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Tesseract-OCR\tesseract.exe"),
    ):
        if os.path.exists(_p):
            pytesseract.pytesseract.tesseract_cmd = _p
            break


# ----------------------------------------------------------------------------
# Windows-only: keep the scoreboard on top of fullscreen Roblox, click-through,
# no focus stealing, and global hotkeys. (Does nothing on other systems.)
# ----------------------------------------------------------------------------
IS_WIN = sys.platform == "win32"
GWL_EXSTYLE = -20
WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW = 0x8, 0x20, 0x80
WS_EX_APPWINDOW, WS_EX_NOACTIVATE = 0x40000, 0x08000000

if IS_WIN:
    import ctypes.wintypes as wt
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    _GetWL = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    _SetWL = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    _GetWL.restype = ctypes.c_ssize_t
    _GetWL.argtypes = [wt.HWND, ctypes.c_int]
    _SetWL.restype = ctypes.c_ssize_t
    _SetWL.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.GetAncestor.restype = wt.HWND
    user32.GetAncestor.argtypes = [wt.HWND, ctypes.c_uint]
    user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_uint]


def _hwnd(tkwin):
    return user32.GetAncestor(tkwin.winfo_id(), 2)   # GA_ROOT


def win_pin_on_top(tkwin, frame_changed=False):
    """Put the window back on top of everything (incl. fullscreen Roblox) without
    taking focus away from the game."""
    if not IS_WIN:
        try:
            tkwin.lift()
        except Exception:
            pass
        return
    try:
        flags = 0x1 | 0x2 | 0x10 | 0x200 | (0x20 if frame_changed else 0)
        user32.SetWindowPos(_hwnd(tkwin), wt.HWND(-1), 0, 0, 0, 0, flags)  # HWND_TOPMOST
    except Exception:
        pass


def win_set_style(tkwin, click_through):
    """No taskbar icon, never steals focus, optional click-through."""
    if not IS_WIN:
        return
    try:
        hwnd = _hwnd(tkwin)
        ex = _GetWL(hwnd, GWL_EXSTYLE)
        ex |= WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
        ex &= ~WS_EX_APPWINDOW
        ex = ex | WS_EX_TRANSPARENT if click_through else ex & ~WS_EX_TRANSPARENT
        _SetWL(hwnd, GWL_EXSTYLE, ex)
        win_pin_on_top(tkwin, frame_changed=True)
    except Exception:
        pass


def win_set_normal(tkwin):
    """Undo the pinned styles: normal window with a taskbar button, Alt+Tab-able."""
    if not IS_WIN:
        return
    try:
        hwnd = _hwnd(tkwin)
        ex = _GetWL(hwnd, GWL_EXSTYLE)
        ex &= ~(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT)
        ex |= WS_EX_APPWINDOW
        _SetWL(hwnd, GWL_EXSTYLE, ex)
        # HWND_NOTOPMOST, keep position/size, refresh frame
        user32.SetWindowPos(hwnd, wt.HWND(-2), 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x20)
    except Exception:
        pass


HOTKEYS = [  # (action, key code, label)  - all are Ctrl + Shift + key
    ("toggle_hide", 0x48, "H"),
    ("toggle_lock", 0x4C, "L"),
    ("toggle_pin", 0x54, "T"),
    ("bigger", 0x26, "Up"),
    ("smaller", 0x28, "Down"),
    ("toggle_players", 0x50, "P"),
    ("reset", 0x52, "R"),
]


class Hotkeys(threading.Thread):
    """Global Ctrl+Shift hotkeys that work even while Roblox is focused."""

    def __init__(self, out_q):
        super().__init__(daemon=True)
        self.out_q = out_q
        self.tid = None
        self.failed = []

    def run(self):
        if not IS_WIN:
            return
        self.tid = kernel32.GetCurrentThreadId()
        MOD = 0x0002 | 0x0004 | 0x4000      # Ctrl + Shift, no auto-repeat
        for i, (name, vk, label) in enumerate(HOTKEYS, start=1):
            if not user32.RegisterHotKey(None, i, MOD, vk):
                self.failed.append("Ctrl+Shift+" + label)
        if self.failed:
            self.out_q.put(("hotkey_fail", ", ".join(self.failed)))
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and 1 <= msg.wParam <= len(HOTKEYS):   # WM_HOTKEY
                self.out_q.put(("hotkey", HOTKEYS[msg.wParam - 1][0]))
        for i in range(1, len(HOTKEYS) + 1):
            user32.UnregisterHotKey(None, i)

    def stop(self):
        if IS_WIN and self.tid:
            user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)   # WM_QUIT


CONFIG_PATH = os.path.join(APP_DIR, "slay_tracker_config.json")

DEFAULT_CONFIG = {
    "team1_name": "Team 1",
    "team2_name": "Team 2",
    "team1": ["", "", "", "", ""],
    "team2": ["", "", "", "", ""],
    "me": "",
    "region": None,          # {"left","top","width","height"} in screen pixels
    "interval": 1.0,         # seconds between checks
    "slay_column": 1,        # which number on a row is slays (1 = first number after the name)
    "brightness": 130,       # text brighter than this counts as text (0-255)
    "overlay_pos": [20, 200],
    "scale": 1.0,            # scoreboard size (0.5 = half, 2.0 = double)
    "opacity": 0.88,         # 0.3 = very see-through, 1.0 = solid
    "show_players": True,    # False = only team totals
    "pinned": True,          # True = stays on top of the game; False = normal window you Alt+Tab to
    "locked": False,
    "aliases": {},           # what hard-to-read names looked like to the text reader
    "anchors_hint": {},      # rows you picked in Test read: {player: slays at that time}         # True = clicks go through the scoreboard to the game
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    for key in ("team1", "team2"):
        cfg[key] = (list(cfg.get(key) or []) + [""] * 5)[:5]
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


# ----------------------------------------------------------------------------
# Reading the leaderboard
# ----------------------------------------------------------------------------
def normalize(s):
    return re.sub(r"[^a-z0-9_]", "", s.lower())


# Common OCR mix-ups for digits (only used on short, number-like words)
_DIGIT_FIX = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1"})


def as_number(tok):
    t = tok.strip(".,:;()[]{}'\"")
    if not t:
        return None
    if t.isdigit():
        return int(t)
    # Thousands separators: "20.199" or "20,199" -> 20199 (money like "5,5M" doesn't match)
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", t):
        return int(re.sub(r"[.,]", "", t))
    if len(t) == 1 and t in "cCDQU":   # a lone "0" is sometimes misread as one of these
        return 0
    fixed = t.translate(_DIGIT_FIX)
    if len(t) <= 4 and fixed.isdigit() and any(c.isdigit() for c in t):
        return int(fixed)
    return None


def preprocess(img, brightness):
    """Grayscale, enlarge 2x (helps small text), keep only bright text pixels."""
    gray = img.convert("L")
    gray = gray.resize((gray.width * 2, gray.height * 2), Image.LANCZOS)
    return gray.point(lambda p: 255 if p > brightness else 0)


class Row(list):
    """A leaderboard row: its words left->right, plus each word's x position (row.xs)."""
    xs = ()


def ocr_lines(bin_img):
    """Run OCR and return the text grouped into rows, each a list of words left->right."""
    data = pytesseract.image_to_data(
        ImageOps.invert(bin_img),          # dark text on white reads best
        config="--psm 11",
        output_type=pytesseract.Output.DICT,
    )
    words = []
    for i, txt in enumerate(data["text"]):
        txt = (txt or "").strip()
        if not txt:
            continue
        try:
            if float(data["conf"][i]) < 0:
                continue
        except (TypeError, ValueError):
            continue
        h = data["height"][i]
        words.append((data["top"][i] + h / 2, data["left"][i] + data["width"][i] / 2, h, txt))
    words.sort()
    rows = []
    for cy, x, h, txt in words:
        if rows and abs(cy - rows[-1]["cy"]) < max(h, rows[-1]["h"]) * 0.6:
            r = rows[-1]
            r["words"].append((x, txt))
            n = len(r["words"])
            r["cy"] = (r["cy"] * (n - 1) + cy) / n
            r["h"] = max(r["h"], h)
        else:
            rows.append({"cy": cy, "h": h, "words": [(x, txt)]})
    out = []
    for r in rows:
        words = sorted(r["words"])
        row = Row(t for _, t in words)
        row.xs = [x for x, _ in words]
        row.cy, row.h = r["cy"], r["h"]
        out.append(row)
    return out


def read_rows(bin_img, slay_column=1):
    """OCR the leaderboard, then re-read just the Slays column with a digits-only
    reader for rows where the number got skipped (single digits like "7" often are)."""
    rows = ocr_lines(bin_img)
    col = find_slays_column(rows, slay_column)
    if not col:
        return rows
    lo, hi = col
    missing = [r for r in rows if r and not any(lo <= x <= hi and as_number(t) is not None
                                                for t, x in zip(r, r.xs))]
    if not missing:
        return rows
    x0, x1 = max(0, int(lo - 20)), min(bin_img.width, int(hi + 20))
    strip = ImageOps.invert(bin_img.crop((x0, 0, x1, bin_img.height)))
    data = pytesseract.image_to_data(
        strip, config="--psm 6 -c tessedit_char_whitelist=0123456789.,",
        output_type=pytesseract.Output.DICT)
    for i, txt in enumerate(data["text"]):
        n = as_number((txt or "").strip())
        if n is None:
            continue
        cy = data["top"][i] + data["height"][i] / 2
        cx = x0 + data["left"][i] + data["width"][i] / 2
        for r in missing:
            if abs(cy - r.cy) < max(r.h, data["height"][i]) * 0.7:
                k = sum(1 for x in r.xs if x < cx)     # keep words in left->right order
                r.insert(k, txt.strip())
                r.xs = list(r.xs[:k]) + [cx] + list(r.xs[k:])
                missing.remove(r)
                break
    return rows


def skeleton(s):
    """Simplified form of a name for matching: caps don't matter, look-alike
    characters count as the same (l I i 1 | !  ->  l,   O 0  ->  o), and
    underscores/spaces/symbols are ignored. So "lIlIlI" == "lilili" == "LILILI"."""
    s = s.lower().replace("|", "l").replace("!", "l")
    s = re.sub(r"[^a-z0-9]", "", s)
    s = s.translate(str.maketrans({"i": "l", "1": "l", "0": "o"}))
    return s.replace("rn", "m").replace("vv", "w")   # common OCR mix-ups


def _match_score(typed, row_name):
    """How well a typed name matches a leaderboard name (both skeletons). 0..1"""
    if not typed or not row_name:
        return 0.0
    if typed == row_name:
        return 1.0
    if len(typed) >= 3 and typed in row_name:          # short name, e.g. "eyes" for eyesore
        return 0.95 if row_name.startswith(typed) else 0.9
    full = SequenceMatcher(None, typed, row_name).ratio()
    if len(typed) <= 4 and full < 0.8:     # short names need a close match
        full = 0.0
    # Very different lengths = different name (stops "vivip" matching the "VIP" header)
    if min(len(typed), len(row_name)) / max(len(typed), len(row_name)) < 0.7:
        full = 0.0
    partial = 0.0
    if len(typed) >= 3 and len(typed) < len(row_name):  # short name with a misread letter
        n = len(typed)
        best = max(SequenceMatcher(None, typed, row_name[i:i + n]).ratio()
                   for i in range(len(row_name) - n + 1))
        if best >= 0.8:
            partial = best * 0.95
    return max(full, partial)


def find_slays_column(rows, slay_column=1):
    """Find where the Slays column is (x range), from where numbers line up across rows.
    Digits at the end of a name (e.g. "girl188") land in random places, so they
    don't form a column and get ignored."""
    pts, rows_with_nums = [], 0
    for row in rows:
        xs = getattr(row, "xs", ())
        got = [x for t, x in zip(row, xs) if as_number(t) is not None]
        if got:
            rows_with_nums += 1
            pts += got
    if rows_with_nums < 3:
        return None
    pts.sort()
    clusters = [[pts[0]]]
    for x in pts[1:]:
        if x - clusters[-1][-1] > 40:
            clusters.append([x])
        else:
            clusters[-1].append(x)
    big = [c for c in clusters if len(c) >= max(2, 0.4 * rows_with_nums)]
    if len(big) < slay_column:
        return None
    c = big[slay_column - 1]
    return min(c) - 30, max(c) + 30


GROUP_NAMES = {"vlp", "nonvlp", "novlp", "nocrew", "notvlp"}   # skeletons of VIP / NONVIP / Nocrew


def find_group_rows(parsed):
    """Indexes of group header rows. A group row's number equals the sum of the
    player rows right under it (VIP 88.363 = 20.199 + 17.582 + ...)."""
    groups = set()
    for i, (_, raw, sk, v) in enumerate(parsed):
        if sk in GROUP_NAMES:
            groups.add(i)
            continue
        if v <= 0:
            continue
        total = 0
        for n, j in enumerate(range(i + 1, len(parsed)), start=1):
            total += parsed[j][3]
            if total == v and n >= 3 and v >= 20:
                groups.add(i)
                break
            if total > v:
                break
    return groups


def parse_rows(rows, players, slay_column=1, min_score=0.75, anchors=None, aliases=None,
               window=300):
    """Match leaderboard rows to the typed player names.

    1. By name (caps, look-alike letters and short names are fine).
    2. For names the text reader can't spell (like "lIlIlI"): by number. Lifetime
       slays only go up, so the row whose number is just above the player's last
       known total is them.  (anchors = {player: last known total})
    3. By what the name looked like last time it was read (aliases).

    Returns (found {player: slays}, unclaimed [(text, slays, skeleton)], learned {player: skeleton})
    """
    anchors = anchors or {}
    aliases = aliases or {}
    typed = {p: skeleton(p) for p in players if skeleton(p)}

    parsed = []                     # (row index, raw text, skeleton, slays)
    col = find_slays_column(rows, slay_column)
    for ri, tokens in enumerate(rows):
        xs = getattr(tokens, "xs", ())
        if col and len(xs) == len(tokens):
            lo, hi = col
            mid = (lo + hi) / 2
            name_toks = [t for t, x in zip(tokens, xs) if x < lo]
            in_col = [(abs(x - mid), as_number(t)) for t, x in zip(tokens, xs)
                      if lo <= x <= hi and as_number(t) is not None]
            if name_toks and in_col:
                parsed.append((ri, " ".join(name_toks), skeleton("".join(name_toks)), min(in_col)[1]))
            continue
        name_toks, nums = [], []
        for t in tokens:
            n = as_number(t)
            if n is not None:
                if name_toks:       # ignore numbers before the name (rank, etc.)
                    nums.append(n)
            elif not nums:
                name_toks.append(t)
        raw = "".join(name_toks)
        if len(nums) < slay_column:
            continue
        parsed.append((ri, " ".join(name_toks), skeleton(raw), nums[slay_column - 1]))

    # Leave out group rows like "VIP" / "Nocrew" (their number is the total of the rows below)
    groups = find_group_rows(parsed)
    typed_sk = [skeleton(p) for p in players if skeleton(p)]

    def is_player(rn):   # a row that clearly matches one of your players is never a group row
        return rn not in GROUP_NAMES and any(_match_score(t, rn) >= 0.9 for t in typed_sk)
    parsed = [r for k, r in enumerate(parsed) if k not in groups or is_player(r[2])]

    # 1. by name
    candidates = []
    for ri, raw, rn, value in parsed:
        if not rn:
            continue
        for p, sk in typed.items():
            score = _match_score(sk, rn)
            if score >= min_score:
                # tie-break on exact letters/caps, for names like "lIlI" vs "IlIl"
                exact = SequenceMatcher(None, re.sub(r"\W", "", p), raw.replace(" ", "")).ratio()
                candidates.append((score, exact, p, ri, value))
    candidates.sort(key=lambda c: (c[0], c[1]), reverse=True)
    found, used = {}, set()
    for score, exact, p, ri, value in candidates:
        if p not in found and ri not in used:
            found[p] = value
            used.add(ri)

    def alias_score(p, rn):
        al = aliases.get(alias_key(p)) or []
        return max((_match_score(a, rn) for a in al), default=0.0)

    learned = {}
    # 2. by number, for players we've already identified once
    for p in typed:
        if p in found or p not in anchors:
            continue
        last = anchors[p]
        options = [r for r in parsed if r[0] not in used and last <= r[3] <= last + window]
        if len(options) > 1:
            ranked = sorted(options, key=lambda r: alias_score(p, r[2]), reverse=True)
            s0, s1 = alias_score(p, ranked[0][2]), alias_score(p, ranked[1][2])
            options = [ranked[0]] if s0 >= 0.6 and s0 - s1 >= 0.15 else []
        if len(options) == 1:
            ri, raw, rn, value = options[0]
            found[p] = value
            used.add(ri)
            learned[p] = rn

    # 3. first sighting by remembered look
    for p in typed:
        if p in found or p in anchors:
            continue
        options = [r for r in parsed if r[0] not in used and alias_score(p, r[2]) >= 0.75]
        if len(options) == 1:
            ri, raw, rn, value = options[0]
            found[p] = value
            used.add(ri)

    unclaimed = [(raw, value, rn) for ri, raw, rn, value in parsed if ri not in used]
    return found, unclaimed, learned


def alias_key(player):
    # Lowercase but NOT simplified, so "lIlIlI" and "IlIlIl" stay different players
    return player.strip().lower()


def add_alias(cfg, player, row_skeleton):
    """Remember what a hard-to-read name looked like to the text reader."""
    if not row_skeleton or len(row_skeleton) < 2:
        return
    lst = cfg.setdefault("aliases", {}).setdefault(alias_key(player), [])
    if row_skeleton not in lst:
        lst.insert(0, row_skeleton)
        del lst[5:]


def clean_name(raw):
    """Drop crew-icon junk the text reader puts before a name, e.g. "(B eyesore" -> "eyesore"."""
    toks = raw.split()
    while len(toks) > 1 and (re.search(r"[^A-Za-z0-9_]", toks[0]) or len(toks[0]) <= 2):
        toks.pop(0)
    name = " ".join(toks).strip() or raw.strip() or "?"
    return re.sub(r" (\d+)\b", r"\1", name)     # "the_realgirl 188" -> "the_realgirl188"


def fmt(n):
    return f"{n:,}".replace(",", ".")


class Stabilizer:
    """The leaderboard shows LIFETIME slays, so this remembers each player's number
    when the match starts (baseline) and counts how much it has gone up since.

    It also ignores one-frame misreads: a new number must be read twice in a row
    (3 times if it went down or jumped by more than 300) before it's accepted."""

    def __init__(self):
        self.confirmed = {}   # latest lifetime total read from the leaderboard
        self.baseline = {}    # lifetime total when the match started
        self.pending = {}

    def match_slays(self, player):
        if player not in self.confirmed:
            return None       # not seen yet
        return max(0, self.confirmed[player] - self.baseline.get(player, self.confirmed[player]))

    def feed(self, player, value):
        cur = self.confirmed.get(player)
        if value == cur:
            self.pending.pop(player, None)
            return False
        pv, cnt = self.pending.get(player, (None, 0))
        cnt = cnt + 1 if pv == value else 1
        self.pending[player] = (value, cnt)
        normal_step = cur is None or 0 < value - cur <= 300
        if cnt >= (2 if normal_step else 3):
            self.confirmed[player] = value
            self.baseline.setdefault(player, value)   # first time seen = match start
            self.pending.pop(player, None)
            return True
        return False

    def identify(self, player, value):
        """You picked this player's row by hand: count from here."""
        self.confirmed[player] = value
        self.baseline[player] = value
        self.pending.pop(player, None)

    def reset(self):
        """New match: everyone's current total becomes the new starting point."""
        self.baseline = dict(self.confirmed)
        self.pending.clear()


# ----------------------------------------------------------------------------
# Background scanner (runs in its own thread)
# ----------------------------------------------------------------------------
class Scanner(threading.Thread):
    def __init__(self, cfg, out_q):
        super().__init__(daemon=True)
        self.region = dict(cfg["region"])
        self.players = [p for p in cfg["team1"] + cfg["team2"] if p.strip()]
        self.slay_column = int(cfg["slay_column"])
        self.brightness = int(cfg["brightness"])
        self.interval = max(0.5, float(cfg["interval"]))
        self.out_q = out_q
        self.anchors = {}            # shared with the scoreboard: last known totals
        self.aliases = cfg.get("aliases", {})
        self.stop_evt = threading.Event()
        self.paused = False
        self.has_pending = False   # set by the UI when a count is waiting for confirmation

    def stop(self):
        self.stop_evt.set()

    def run(self):
        last_bin = None
        last_ocr = 0.0
        with _MSS() as sct:
            while not self.stop_evt.is_set():
                t0 = time.time()
                if not self.paused:
                    try:
                        shot = sct.grab(self.region)
                        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                        bin_img = preprocess(img, self.brightness)

                        # Skip OCR when the leaderboard text hasn't changed.
                        changed = True
                        if last_bin is not None and last_bin.size == bin_img.size:
                            diff = ImageChops.difference(bin_img, last_bin)
                            # Even one digit changing (12 -> 13) flips a few dozen pixels.
                            changed = diff.histogram()[255] > max(15, bin_img.width * bin_img.height * 0.0001)
                        must_read = changed or self.has_pending or (t0 - last_ocr) > 5

                        if must_read:
                            rows = read_rows(bin_img, self.slay_column)
                            found, unclaimed, learned = parse_rows(
                                rows, self.players, self.slay_column,
                                anchors=dict(self.anchors), aliases=dict(self.aliases))
                            last_bin, last_ocr = bin_img, time.time()
                            self.out_q.put(("readings", {"found": found, "unclaimed": unclaimed,
                                                         "learned": learned}))
                        else:
                            self.out_q.put(("idle", None))
                    except pytesseract.TesseractNotFoundError:
                        self.out_q.put(("fatal", "Tesseract isn't installed (or wasn't found)."))
                        return
                    except Exception as e:
                        self.out_q.put(("error", str(e)))
                self.stop_evt.wait(max(0.05, self.interval - (time.time() - t0)))


class LiveRows(threading.Thread):
    """Reads the leaderboard about once a second for the setup windows."""

    def __init__(self, region, brightness, out_q, slay_column=1, interval=1.0):
        super().__init__(daemon=True)
        self.region, self.brightness, self.out_q, self.interval = dict(region), int(brightness), out_q, interval
        self.slay_column = int(slay_column)
        self.stop_evt = threading.Event()

    def stop(self):
        self.stop_evt.set()

    def run(self):
        with _MSS() as sct:
            while not self.stop_evt.is_set():
                try:
                    shot = sct.grab(self.region)
                    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                    self.out_q.put(("rows", read_rows(preprocess(img, self.brightness), self.slay_column)))
                except pytesseract.TesseractNotFoundError:
                    self.out_q.put(("fatal", None))
                    return
                except Exception:
                    pass
                self.stop_evt.wait(self.interval)


# ----------------------------------------------------------------------------
# Screen helpers
# ----------------------------------------------------------------------------
def grab_primary_screen():
    with _MSS() as sct:
        mon = sct.monitors[1]
        shot = sct.grab(mon)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        return img, mon


def grab_region(region):
    with _MSS() as sct:
        shot = sct.grab(region)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


BG = "#15171c"
PANEL = "#1f232b"
FG = "#e8eaed"
DIM = "#8a919e"
T1 = "#4da3ff"
T2 = "#ff5c5c"
GOOD = "#3ddc84"
FONT = "Segoe UI"


# ----------------------------------------------------------------------------
# Setup window
# ----------------------------------------------------------------------------
class SetupWindow:
    def __init__(self, root, fresh=False):
        self.root = root
        self.cfg = load_config()
        if fresh:
            # Every time the tracker is opened: start with empty teams and no leaderboard area.
            # (Scoreboard look and remembered hard-to-read names are kept.)
            self.cfg.update({"team1_name": "Team 1", "team2_name": "Team 2",
                             "team1": [""] * 5, "team2": [""] * 5, "me": "",
                             "region": None, "anchors_hint": {}})
            save_config(self.cfg)
        self.overlay = None
        self.slot_info = {}   # (team, slot) -> (name when picked, slays then, look)
        self.saved_match = None   # score kept when you open setup mid-match
        root.title("Slay Tracker - Setup  (by eyesore)")
        root.configure(bg=BG)
        root.resizable(False, False)
        self._build()

    def _entry(self, parent, value, width=18):
        e = tk.Entry(parent, width=width, bg=PANEL, fg=FG, insertbackground=FG,
                     relief="flat", font=(FONT, 10))
        e.insert(0, value)
        return e

    def _build(self):
        r = self.root
        head = tk.Frame(r, bg=BG)
        head.grid(row=0, column=0, columnspan=2, pady=(12, 0))
        tk.Label(head, text="Slay Tracker", bg=BG, fg=FG, font=(FONT, 16, "bold")).pack()
        tk.Label(head, text="by eyesore", bg=BG, fg="#c77dff", font=(FONT, 9, "italic")).pack()
        tk.Label(r, text="Use 'Pick players' to click people into teams, or type names (any caps / short names work)",
                 bg=BG, fg=DIM, font=(FONT, 9)).grid(row=1, column=0, columnspan=2, pady=(0, 8))

        self.team_name_entries, self.player_entries = [], []
        for col, (key, color) in enumerate((("team1", T1), ("team2", T2))):
            f = tk.Frame(r, bg=BG)
            f.grid(row=2, column=col, padx=12, sticky="n")
            ne = self._entry(f, self.cfg[key + "_name"])
            ne.configure(fg=color, font=(FONT, 11, "bold"))
            ne.pack(pady=(0, 6), fill="x")
            self.team_name_entries.append(ne)
            ents = []
            for i in range(5):
                e = self._entry(f, self.cfg[key][i])
                e.pack(pady=2, fill="x")
                ents.append(e)
            self.player_entries.append(ents)

        mf = tk.Frame(r, bg=BG)
        mf.grid(row=3, column=0, columnspan=2, pady=(10, 0))
        tk.Label(mf, text="Your name (gets a star):", bg=BG, fg=FG, font=(FONT, 10)).pack(side="left")
        self.me_entry = self._entry(mf, self.cfg["me"], 20)
        self.me_entry.pack(side="left", padx=6)

        af = tk.Frame(r, bg=BG)
        af.grid(row=4, column=0, columnspan=2, pady=(12, 0))
        self.area_label = tk.Label(af, bg=BG, fg=DIM, font=(FONT, 9))
        self.area_label.pack()
        self._update_area_label()
        bf = tk.Frame(af, bg=BG)
        bf.pack(pady=4)
        self._button(bf, "Select leaderboard area", self.select_area).pack(side="left", padx=4)
        pick = self._button(bf, "Pick players", self.pick_players)
        pick.configure(bg="#2d6a4f")
        pick.pack(side="left", padx=4)
        self._button(bf, "Check players", self.check_players).pack(side="left", padx=4)

        adv = tk.Frame(r, bg=BG)
        adv.grid(row=5, column=0, columnspan=2, pady=(10, 0))
        self.interval_var = tk.StringVar(value=str(self.cfg["interval"]))
        self.col_var = tk.StringVar(value=str(self.cfg["slay_column"]))
        self.bright_var = tk.StringVar(value=str(self.cfg["brightness"]))
        for label, var, frm, to, inc in (
            ("Check every (sec)", self.interval_var, 0.5, 5, 0.5),
            ("Slays = number #", self.col_var, 1, 5, 1),
            ("Text brightness", self.bright_var, 80, 240, 10),
        ):
            cell = tk.Frame(adv, bg=BG)
            cell.pack(side="left", padx=8)
            tk.Label(cell, text=label, bg=BG, fg=DIM, font=(FONT, 8)).pack()
            tk.Spinbox(cell, from_=frm, to=to, increment=inc, textvariable=var, width=5,
                       bg=PANEL, fg=FG, buttonbackground=PANEL, relief="flat",
                       font=(FONT, 10)).pack()

        look = tk.Frame(r, bg=BG)
        look.grid(row=6, column=0, columnspan=2, pady=(12, 0))
        tk.Label(look, text="SCOREBOARD LOOK", bg=BG, fg=DIM, font=(FONT, 8, "bold")).grid(
            row=0, column=0, columnspan=3)
        self.scale_var = tk.IntVar(value=int(round(self.cfg["scale"] * 100)))
        self.opacity_var = tk.IntVar(value=int(round(self.cfg["opacity"] * 100)))
        self.players_var = tk.BooleanVar(value=self.cfg["show_players"])
        self.pinned_var = tk.BooleanVar(value=self.cfg.get("pinned", True))
        for col, (label, var, frm, to) in enumerate((("Size %", self.scale_var, 50, 200),
                                                      ("Solid %", self.opacity_var, 30, 100))):
            cell = tk.Frame(look, bg=BG)
            cell.grid(row=1, column=col, padx=8)
            tk.Label(cell, text=label, bg=BG, fg=DIM, font=(FONT, 8)).pack()
            tk.Scale(cell, from_=frm, to=to, resolution=10, orient="horizontal", variable=var,
                     length=120, bg=BG, fg=FG, troughcolor=PANEL, highlightthickness=0,
                     font=(FONT, 8)).pack()
        tk.Checkbutton(look, text="Show player list", variable=self.players_var, bg=BG, fg=FG,
                       selectcolor=PANEL, activebackground=BG, activeforeground=FG,
                       font=(FONT, 9)).grid(row=1, column=2, padx=8, sticky="w")
        tk.Checkbutton(look, text="Keep on top of the game (off = normal window to Alt+Tab to)",
                       variable=self.pinned_var, bg=BG, fg=FG, selectcolor=PANEL,
                       activebackground=BG, activeforeground=FG,
                       font=(FONT, 9)).grid(row=2, column=0, columnspan=3, pady=(4, 0))

        keys = ("Hotkeys (work in fullscreen):  Ctrl+Shift+H hide/show  ·  Ctrl+Shift+T pin on/off\n"
                "Ctrl+Shift+L lock (clicks go through)  ·  Ctrl+Shift+↑/↓ size\n"
                "Ctrl+Shift+P player list  ·  Ctrl+Shift+R reset")
        tk.Label(r, text=keys, bg=BG, fg=DIM, font=(FONT, 8), justify="center").grid(
            row=7, column=0, columnspan=2, pady=(10, 0))

        start = self._button(r, "START", self.start, big=True)
        start.grid(row=8, column=0, columnspan=2, pady=14, ipadx=30)

    def _button(self, parent, text, cmd, big=False):
        return tk.Button(parent, text=text, command=cmd, bg=T1 if big else PANEL, fg=FG,
                         activebackground="#2b3140", activeforeground=FG, relief="flat",
                         font=(FONT, 12 if big else 10, "bold" if big else "normal"),
                         cursor="hand2", padx=10, pady=4)

    def _update_area_label(self):
        reg = self.cfg.get("region")
        if reg:
            self.area_label.configure(
                text=f"Leaderboard area: {reg['width']}x{reg['height']} at ({reg['left']}, {reg['top']})",
                fg=GOOD)
        else:
            self.area_label.configure(text="Leaderboard area: not set yet", fg=T2)

    def _collect(self):
        c = self.cfg
        c["team1_name"] = self.team_name_entries[0].get().strip() or "Team 1"
        c["team2_name"] = self.team_name_entries[1].get().strip() or "Team 2"
        c["team1"] = [e.get().strip() for e in self.player_entries[0]]
        c["team2"] = [e.get().strip() for e in self.player_entries[1]]
        # If you renamed someone you picked (e.g. "mil" -> "lIlIlI"), keep their pick
        hints = c.setdefault("anchors_hint", {})
        for (t, i), (old, value, sk) in list(self.slot_info.items()):
            new = c["team%d" % (t + 1)][i]
            if not new:
                del self.slot_info[(t, i)]
            elif new != old:
                hints[new] = value
                hints.pop(old, None)
                add_alias(c, new, sk)
                self.slot_info[(t, i)] = (new, value, sk)
        c["me"] = self.me_entry.get().strip()
        try:
            c["interval"] = min(5.0, max(0.5, float(self.interval_var.get())))
        except ValueError:
            pass
        try:
            c["slay_column"] = min(5, max(1, int(float(self.col_var.get()))))
        except ValueError:
            pass
        try:
            c["brightness"] = min(240, max(60, int(float(self.bright_var.get()))))
        except ValueError:
            pass
        c["scale"] = self.scale_var.get() / 100
        c["opacity"] = self.opacity_var.get() / 100
        c["show_players"] = bool(self.players_var.get())
        c["pinned"] = bool(self.pinned_var.get())
        save_config(c)

    # -- picking the leaderboard area -------------------------------------
    def select_area(self):
        if not messagebox.askokcancel(
                "Select leaderboard area",
                "After you press OK:\n\n"
                "1. Switch to Roblox and open the leaderboard (Tab).\n"
                "2. In 4 seconds a screenshot is taken.\n"
                "3. Drag a box around the names and slay numbers.\n\n"
                "Tip: include every row, but not the title above them."):
            return
        self._collect()
        self.root.withdraw()
        self.root.after(4000, self._show_area_picker)

    def _show_area_picker(self):
        img, mon = grab_primary_screen()
        top = tk.Toplevel(self.root)
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.geometry(f"{mon['width']}x{mon['height']}+{mon['left']}+{mon['top']}")
        canvas = tk.Canvas(top, width=mon["width"], height=mon["height"],
                           highlightthickness=0, cursor="crosshair")
        canvas.pack()
        photo = ImageTk.PhotoImage(img)
        canvas.create_image(0, 0, image=photo, anchor="nw")
        canvas.photo = photo
        canvas.create_rectangle(0, 0, mon["width"], 44, fill="#000000", stipple="gray50", outline="")
        canvas.create_text(mon["width"] // 2, 22, fill="white", font=(FONT, 14, "bold"),
                           text="Drag a box around the leaderboard   -   Esc to cancel")
        state = {"start": None, "rect": None}

        def press(e):
            state["start"] = (e.x, e.y)
            if state["rect"]:
                canvas.delete(state["rect"])
            state["rect"] = canvas.create_rectangle(e.x, e.y, e.x, e.y, outline="#ff3b3b", width=3)

        def drag(e):
            if state["start"]:
                x0, y0 = state["start"]
                canvas.coords(state["rect"], x0, y0, e.x, e.y)

        def release(e):
            if not state["start"]:
                return
            x0, y0 = state["start"]
            x1, y1 = e.x, e.y
            left, right = sorted((x0, x1))
            upper, lower = sorted((y0, y1))
            if right - left < 20 or lower - upper < 20:
                return
            self.cfg["region"] = {"left": mon["left"] + left, "top": mon["top"] + upper,
                                  "width": right - left, "height": lower - upper}
            save_config(self.cfg)
            close()
            self._update_area_label()
            players = [e.get() for t in self.player_entries for e in t if e.get().strip()]
            self.root.after(200, self.check_players if players else self.pick_players)

        def close(e=None):
            top.destroy()
            self.root.deiconify()

        canvas.bind("<ButtonPress-1>", press)
        canvas.bind("<B1-Motion>", drag)
        canvas.bind("<ButtonRelease-1>", release)
        top.bind("<Escape>", close)
        top.focus_force()

    # -- live reading for the setup windows ---------------------------------------
    def _start_live(self, win, on_rows):
        """Read the leaderboard about once a second while `win` is open."""
        q = queue.Queue()
        reader = LiveRows(self.cfg["region"], self.cfg["brightness"], q, self.cfg["slay_column"])
        reader.start()

        def poll():
            if not win.winfo_exists():
                reader.stop()
                return
            try:
                while True:
                    kind, payload = q.get_nowait()
                    if kind == "rows":
                        on_rows(payload)
                    elif kind == "fatal":
                        reader.stop()
                        messagebox.showerror("Slay Tracker", TESSERACT_HELP, parent=win)
                        win.destroy()
                        return
            except queue.Empty:
                pass
            win.after(250, poll)

        def close():
            reader.stop()
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", close)
        poll()
        return close

    def _small(self, parent, text, color, cmd):
        b = tk.Label(parent, text=text, bg=color, fg="white", font=(FONT, 9, "bold"),
                     padx=8, pady=2, cursor="hand2")
        b.bind("<Button-1>", lambda e: cmd())
        return b

    def _live_window(self, title, line1, line2):
        win = tk.Toplevel(self.root)
        win.title(title)
        win.configure(bg=BG)
        win.attributes("-topmost", True)     # stays visible over Roblox while you scroll
        tk.Label(win, text=line1, bg=BG, fg=FG, font=(FONT, 13, "bold")).pack(padx=14, pady=(12, 0))
        tk.Label(win, text=line2, bg=BG, fg=DIM, font=(FONT, 9), justify="center").pack(padx=14, pady=(2, 8))
        return win

    # -- pick players by clicking them -----------------------------------------
    def pick_players(self):
        if not self.cfg.get("region"):
            messagebox.showinfo("Slay Tracker", "Select the leaderboard area first.")
            return
        self._collect()
        win = self._live_window(
            "Pick players", "Click each player into a team",
            "Open the leaderboard in Roblox - everyone on it shows up here.\n"
            "Scroll the leaderboard to add people further down. Click a team again to remove.")
        waiting = tk.Label(win, text="Looking for the leaderboard...", bg=BG, fg="#ffb020", font=(FONT, 10))
        waiting.pack(pady=4)
        listf = tk.Frame(win, bg=BG)
        listf.pack(padx=12)
        seen = {}          # key -> {"name", "value", "sk", "status"}

        def slot_of(name):
            for t in (0, 1):
                for i, e in enumerate(self.player_entries[t]):
                    if e.get().strip() and skeleton(e.get()) == skeleton(name):
                        return t, i
            return None

        def refresh():
            me = skeleton(self.me_entry.get())
            for key, row in seen.items():
                where = slot_of(row["name"])
                star = "  ★" if me and skeleton(row["name"]) == me else ""
                if where is None:
                    row["status"].configure(text=star.strip(), fg=DIM)
                else:
                    t = where[0]
                    row["status"].configure(
                        text=(self.team_name_entries[t].get() or "Team %d" % (t + 1)) + star, fg=(T1, T2)[t])

        def assign(key, team):
            row = seen[key]
            name, value, sk = row["name"], row["value"], row["sk"]
            where = slot_of(name)
            if where is not None:
                t, i = where
                self.player_entries[t][i].delete(0, "end")
                self.slot_info.pop((t, i), None)
                self.cfg.get("anchors_hint", {}).pop(name, None)
                if t == team:            # clicked the same team again = remove
                    refresh()
                    return
            empty = [i for i, e in enumerate(self.player_entries[team]) if not e.get().strip()]
            if not empty:
                messagebox.showinfo("Slay Tracker", "That team already has 5 players.", parent=win)
                refresh()
                return
            i = empty[0]
            self.player_entries[team][i].insert(0, name)
            self.slot_info[(team, i)] = (name, value, sk)
            self.cfg.setdefault("anchors_hint", {})[name] = value
            add_alias(self.cfg, name, sk)
            refresh()

        def set_me(key):
            self.me_entry.delete(0, "end")
            self.me_entry.insert(0, seen[key]["name"])
            refresh()

        def on_rows(ocr_rows):
            _, rows, _ = parse_rows(ocr_rows, [], self.cfg["slay_column"])
            if rows:
                waiting.pack_forget()
            for raw, value, sk in rows:
                name = clean_name(raw)
                key = skeleton(name) or name
                if key in seen:
                    seen[key]["value"] = value
                    seen[key]["val_lbl"].configure(text=fmt(value))
                    continue
                r = len(seen)
                tk.Label(listf, text=name, bg=BG, fg=FG, font=(FONT, 10), width=18, anchor="w").grid(
                    row=r, column=0, padx=(0, 4), sticky="w")
                val_lbl = tk.Label(listf, text=fmt(value), bg=BG, fg=DIM, font=(FONT, 9), width=8, anchor="e")
                val_lbl.grid(row=r, column=1, padx=4)
                self._small(listf, "Team 1", T1, lambda k=key: assign(k, 0)).grid(row=r, column=2, padx=2, pady=2)
                self._small(listf, "Team 2", T2, lambda k=key: assign(k, 1)).grid(row=r, column=3, padx=2, pady=2)
                self._small(listf, "★ me", "#3a3f4b", lambda k=key: set_me(k)).grid(row=r, column=4, padx=2, pady=2)
                status = tk.Label(listf, text="", bg=BG, fg=DIM, font=(FONT, 9, "bold"), width=12, anchor="w")
                status.grid(row=r, column=5, padx=(4, 0))
                seen[key] = {"name": name, "value": value, "sk": sk, "status": status, "val_lbl": val_lbl}
            refresh()

        def clear_teams():
            for t in (0, 1):
                for e in self.player_entries[t]:
                    e.delete(0, "end")
            self.slot_info.clear()
            refresh()

        bottom = tk.Frame(win, bg=BG)
        bottom.pack(pady=12)
        self._button(bottom, "Clear teams", clear_teams).pack(side="left", padx=6)
        close = self._start_live(win, on_rows)
        done = self._button(bottom, "Done", lambda: (self._collect(), close()), big=True)
        done.pack(side="left", padx=6, ipadx=16)
        tk.Label(win, text="Group rows like VIP are left out automatically. You can rename anyone in the setup boxes.",
                 bg=BG, fg=DIM, font=(FONT, 8)).pack(pady=(0, 10), padx=10)

    # -- check players -----------------------------------------------------
    def check_players(self):
        if not self.cfg.get("region"):
            messagebox.showinfo("Slay Tracker", "Select the leaderboard area first.")
            return
        self._collect()
        players = [p for p in self.cfg["team1"] + self.cfg["team2"] if p]
        if not players:
            messagebox.showinfo("Slay Tracker", "Add players first (use 'Pick players').")
            return
        win = self._live_window(
            "Check players", "Checking the leaderboard",
            "Open the leaderboard in Roblox. Players turn green when found.\n"
            "Missing someone? Scroll the leaderboard down.")
        status = tk.Label(win, text="Looking for the leaderboard...", bg=BG, fg="#ffb020", font=(FONT, 12, "bold"))
        status.pack(pady=(0, 6))
        listf = tk.Frame(win, bg=BG)
        listf.pack(padx=14)
        hints = self.cfg.get("anchors_hint", {})
        found = {p: hints[p] for p in players if p in hints}    # picked = already found
        last = {"unclaimed": [], "raw": []}
        widgets = {}
        for r, p in enumerate(players):
            tk.Label(listf, text=p, bg=BG, fg=FG, font=(FONT, 10), width=18, anchor="w").grid(row=r, column=0, sticky="w")
            mark = tk.Label(listf, text="not found", bg=BG, fg=DIM, font=(FONT, 10, "bold"), width=12, anchor="w")
            mark.grid(row=r, column=1, padx=6)
            btn = self._small(listf, "Pick row", "#3a3f4b", lambda pl=p: pick_row(pl))
            btn.grid(row=r, column=2, pady=2)
            widgets[p] = (mark, btn)

        def refresh():
            for p, (mark, btn) in widgets.items():
                if p in found:
                    mark.configure(text="✓ " + fmt(found[p]), fg=GOOD)
                    btn.grid_remove()
                else:
                    mark.configure(text="not found", fg=DIM)
                    btn.grid()
            n = len(found)
            if not last["raw"] and n < len(players):
                return
            if n == len(players):
                status.configure(text=f"✓ All {n} players found - you're ready!", fg=GOOD)
            else:
                status.configure(text=f"Found {n} of {len(players)}", fg="#ffb020")

        def pick_row(player):
            pop = tk.Toplevel(win)
            pop.title("Pick row")
            pop.configure(bg=PANEL)
            pop.attributes("-topmost", True)
            tk.Label(pop, text=f"Which row is {player}?", bg=PANEL, fg=FG,
                     font=(FONT, 11, "bold")).pack(padx=12, pady=(10, 2))
            tk.Label(pop, text="(only rows that aren't matched to anyone are listed)", bg=PANEL, fg=DIM,
                     font=(FONT, 8)).pack(padx=12)
            if not last["unclaimed"]:
                tk.Label(pop, text="No unmatched rows right now. Scroll the leaderboard and try again.",
                         bg=PANEL, fg=DIM, font=(FONT, 9)).pack(padx=12, pady=8)
            for raw, value, sk in last["unclaimed"][:15]:
                def choose(v=value, k=sk):
                    self.cfg.setdefault("anchors_hint", {})[player] = v
                    add_alias(self.cfg, player, k)
                    save_config(self.cfg)
                    found[player] = v
                    pop.destroy()
                    refresh()
                b = tk.Label(pop, text=f"{clean_name(raw)[:18]:<18}  {fmt(value)}", bg=BG, fg=FG,
                             font=("Consolas", 10), anchor="w", padx=8, pady=3, cursor="hand2")
                b.pack(fill="x", padx=10, pady=1)
                b.bind("<Button-1>", lambda e, c=choose: c())
            tk.Button(pop, text="Cancel", command=pop.destroy, bg=PANEL, fg=FG, relief="flat").pack(pady=8)

        details = tk.Text(win, width=52, height=10, bg=PANEL, fg=FG, relief="flat", font=("Consolas", 9))

        def toggle_details():
            if details.winfo_ismapped():
                details.pack_forget()
            else:
                details.pack(padx=12, pady=(0, 8), before=bottom)

        def on_rows(ocr_rows):
            f, unclaimed, _ = parse_rows(ocr_rows, players, self.cfg["slay_column"],
                                         anchors=dict(self.cfg.get("anchors_hint", {})),
                                         aliases=self.cfg.get("aliases", {}))
            found.update(f)
            last["unclaimed"], last["raw"] = unclaimed, ocr_rows
            details.configure(state="normal")
            details.delete("1.0", "end")
            details.insert("1.0", "WHAT IT READ:\n" + "\n".join("  " + " ".join(r) for r in ocr_rows) +
                           "\n\nNames not found? Try a lower 'Text brightness' in setup.\n"
                           "Wrong numbers? Change 'Slays = number #'.")
            details.configure(state="disabled")
            refresh()

        bottom = tk.Frame(win, bg=BG)
        bottom.pack(pady=10)
        tk.Button(bottom, text="details", command=toggle_details, bg=BG, fg=DIM, relief="flat",
                  font=(FONT, 8), cursor="hand2").pack(side="left", padx=6)
        close = self._start_live(win, on_rows)
        self._button(bottom, "Done", lambda: (save_config(self.cfg), close()), big=True).pack(
            side="left", padx=6, ipadx=16)

    # -- start / stop --------------------------------------------------------
    def start(self):
        self._collect()
        if not self.cfg.get("region"):
            messagebox.showinfo("Slay Tracker", "Select the leaderboard area first.")
            return
        if not any(self.cfg["team1"]) or not any(self.cfg["team2"]):
            messagebox.showinfo("Slay Tracker", "Add at least one name to each team.")
            return
        try:
            pytesseract.get_tesseract_version()
        except Exception:
            messagebox.showerror("Slay Tracker", TESSERACT_HELP)
            return
        resume = None
        if self.saved_match and self.saved_match.get("confirmed"):
            players = set(p for p in self.cfg["team1"] + self.cfg["team2"] if p)
            if players & set(self.saved_match["confirmed"]):
                answer = messagebox.askyesnocancel(
                    "Slay Tracker",
                    "Continue the current match and keep the score?\n\n"
                    "Yes = continue      No = start a new match")
                if answer is None:
                    return
                if answer:
                    resume = self.saved_match
        self.saved_match = None
        self.root.withdraw()
        self.overlay = Overlay(self.root, self.cfg, on_setup=self.back_to_setup, resume=resume)

    def back_to_setup(self, state=None):
        self.overlay = None
        self.saved_match = state
        self.cfg = load_config()
        self.root.deiconify()


TESSERACT_HELP = (
    "Tesseract OCR (the part that reads text) wasn't found.\n\n"
    "Install it from:\nhttps://github.com/UB-Mannheim/tesseract/wiki\n\n"
    "Keep the default install folder, then restart Slay Tracker."
)


# ----------------------------------------------------------------------------
# Live scoreboard overlay
# ----------------------------------------------------------------------------
class Overlay:
    # Base font sizes at 100% size; everything scales from these.
    BASE = {"head": 8, "btn": 11, "team": 10, "score": 28, "dash": 22,
            "lead": 10, "pname": 9, "pval": 10, "status": 8}

    def __init__(self, root, cfg, on_setup, resume=None):
        self.root = root
        self.cfg = cfg
        self.on_setup = on_setup
        self.q = queue.Queue()
        self.stab = Stabilizer()
        if resume:   # continuing a match after visiting setup
            for p, v in resume.get("baseline", {}).items():
                self.stab.baseline[p] = v
            for p, v in resume.get("confirmed", {}).items():
                self.stab.confirmed[p] = v
        self.last_seen = time.time()
        self.status = "starting"
        self.teams = [[p for p in cfg["team1"] if p], [p for p in cfg["team2"] if p]]
        me = skeleton(cfg.get("me", ""))
        self.me = next((p for p in self.teams[0] + self.teams[1] if me and skeleton(p) == me), None)
        self.my_team = 0 if self.me in self.teams[0] else 1 if self.me in self.teams[1] else None

        self.fonts = {
            "head": tkfont.Font(family=FONT, weight="bold"),
            "btn": tkfont.Font(family=FONT),
            "team": tkfont.Font(family=FONT, weight="bold"),
            "score": tkfont.Font(family=FONT, weight="bold"),
            "dash": tkfont.Font(family=FONT),
            "lead": tkfont.Font(family=FONT, weight="bold"),
            "pname": tkfont.Font(family=FONT),
            "pname_me": tkfont.Font(family=FONT, weight="bold"),
            "pval": tkfont.Font(family=FONT, weight="bold"),
            "status": tkfont.Font(family=FONT),
        }

        w = self.win = tk.Toplevel(root)
        w.title("Slay Tracker")
        w.configure(bg=BG)
        w.protocol("WM_DELETE_WINDOW", self.quit)
        pinned = cfg.get("pinned", True)
        w.overrideredirect(pinned)
        w.attributes("-topmost", pinned)
        x, y = cfg.get("overlay_pos", [20, 200])
        w.geometry(f"+{int(x)}+{int(y)}")
        self.hidden = False
        self.hotkey_warning = ""
        self._build()
        self.apply_look()

        self.hotkeys = Hotkeys(self.q)
        self.hotkeys.start()
        self.win.after(300, self._keep_on_top)

        # Scroll wheel over the scoreboard = bigger / smaller
        w.bind_all("<MouseWheel>", self._on_wheel)                     # Windows
        w.bind_all("<Button-4>", lambda e: self.change_scale(+0.1))   # Linux
        w.bind_all("<Button-5>", lambda e: self.change_scale(-0.1))

        self.last_unclaimed, self.last_unclaimed_time = [], 0.0
        self.started = time.time()
        self.hint_baseline_done = bool(resume)
        self.scanner = Scanner(cfg, self.q)
        hints = cfg.get("anchors_hint", {})
        self.scanner.anchors = {p: v for p, v in hints.items() if p in self.teams[0] + self.teams[1]}
        self.scanner.anchors.update(self.stab.confirmed)
        self.scanner.start()
        self._poll()

    def _build(self):
        w, f = self.win, self.fonts
        head = self.head = tk.Frame(w, bg=PANEL)
        head.pack(fill="x")
        title = tk.Label(head, text="  SLAYS", bg=PANEL, fg=DIM, font=f["head"])
        title.pack(side="left")
        credit = tk.Label(head, text="by eyesore", bg=PANEL, fg="#7a5a96", font=f["status"])
        credit.pack(side="left", padx=(4, 0))
        self.lock_lbl = tk.Label(head, text="", bg=PANEL, fg="#ffb020", font=f["head"])
        self.lock_lbl.pack(side="left")
        for key, txt, cmd in (("quit", "✕", lambda: self.ask("Close the tracker?", self.quit)),
                              ("setup", "⚙", lambda: self.ask("Go to setup? (score is kept)", self.setup)),
                              ("pin", "📌", self.toggle_pin),
                              ("reset", "↺", lambda: self.ask("Reset the score to 0?", self.reset)),
                              ("pause", "⏸", self.toggle_pause),
                              ("compact", "▾", self.toggle_players),
                              ("bigger", "+", lambda: self.change_scale(+0.1)),
                              ("smaller", "−", lambda: self.change_scale(-0.1))):
            b = tk.Label(head, text=txt, bg=PANEL, fg=FG, font=f["btn"], padx=4, cursor="hand2")
            b.pack(side="right")
            b.bind("<Button-1>", lambda e, c=cmd: c())
            setattr(self, key + "_btn", b)
        for wid in (head, title, credit):
            wid.bind("<ButtonPress-1>", self._drag_start)
            wid.bind("<B1-Motion>", self._drag_move)
            wid.bind("<ButtonRelease-1>", self._drag_end)

        score = tk.Frame(w, bg=BG)
        score.pack(padx=10, pady=(4, 0))
        tk.Label(score, text=self.cfg["team1_name"], bg=BG, fg=T1, font=f["team"]).grid(row=0, column=0)
        tk.Label(score, text=self.cfg["team2_name"], bg=BG, fg=T2, font=f["team"]).grid(row=0, column=2)
        self.s1 = tk.Label(score, text="0", bg=BG, fg=T1, font=f["score"], width=3)
        self.s1.grid(row=1, column=0)
        tk.Label(score, text="–", bg=BG, fg=DIM, font=f["dash"]).grid(row=1, column=1)
        self.s2 = tk.Label(score, text="0", bg=BG, fg=T2, font=f["score"], width=3)
        self.s2.grid(row=1, column=2)

        self.lead = tk.Label(w, text="Tied", bg=BG, fg=DIM, font=f["lead"])
        self.lead.pack(pady=(0, 4))

        # "Are you sure?" bar, hidden until needed
        self.confirm_bar = tk.Frame(w, bg="#3a2a12")
        self.confirm_text = tk.Label(self.confirm_bar, text="", bg="#3a2a12", fg="#ffcc66", font=f["lead"])
        self.confirm_text.pack(side="left", padx=(8, 6), pady=3)
        no = tk.Label(self.confirm_bar, text="No", bg="#4a4f5c", fg=FG, font=f["btn"], padx=8, cursor="hand2")
        no.pack(side="right", padx=(2, 6), pady=3)
        no.bind("<Button-1>", lambda e: self._hide_confirm())
        yes = tk.Label(self.confirm_bar, text="Yes", bg="#c0392b", fg="white", font=f["btn"], padx=8, cursor="hand2")
        yes.pack(side="right", padx=2, pady=3)
        yes.bind("<Button-1>", lambda e: self._confirm_yes())
        self._confirm_action = None
        self._confirm_job = None

        self.plist = tk.Frame(w, bg=BG)
        self.player_labels = {}
        for col, (team, color) in enumerate(zip(self.teams, (T1, T2))):
            fr = tk.Frame(self.plist, bg=BG)
            fr.grid(row=0, column=col, padx=5, sticky="n")
            for p in team:
                row = tk.Frame(fr, bg=BG)
                row.pack(fill="x")
                is_me = p == self.me
                n = tk.Label(row, text=("★ " if is_me else "") + p, bg=BG, fg=FG if is_me else DIM,
                             font=f["pname_me" if is_me else "pname"], anchor="w", width=14,
                             cursor="hand2")
                n.pack(side="left")
                v = tk.Label(row, text="0", bg=BG, fg=color, font=f["pval"], width=3, anchor="e",
                             cursor="hand2")
                v.pack(side="right")
                for wid in (n, v):   # click a name to pick which leaderboard row is them
                    wid.bind("<Button-1>", lambda e, pl=p: self.pick_row(pl))
                self.player_labels[p] = v

        self.status_lbl = tk.Label(w, text="", bg=BG, fg=DIM, font=f["status"])

    # -- "are you sure?" ---------------------------------------------------------
    def ask(self, text, action):
        self._confirm_action = action
        self.confirm_text.configure(text=text)
        self.confirm_bar.pack(after=self.lead, fill="x", padx=8, pady=(0, 4))
        if self._confirm_job:
            self.win.after_cancel(self._confirm_job)
        self._confirm_job = self.win.after(6000, self._hide_confirm)   # auto-cancel

    def _hide_confirm(self):
        self._confirm_action = None
        self.confirm_bar.pack_forget()
        if self._confirm_job:
            self.win.after_cancel(self._confirm_job)
            self._confirm_job = None

    def _confirm_yes(self):
        action = self._confirm_action
        self._hide_confirm()
        if action:
            action()

    def hotkey_reset(self):
        # Press Ctrl+Shift+R twice within 6 seconds to reset
        if self._confirm_action == self.reset:
            self._confirm_yes()
        else:
            self.ask("Press Ctrl+Shift+R again to reset", self.reset)

    # -- look: size, see-through, compact ---------------------------------------
    def apply_look(self):
        scale = self.cfg.get("scale", 1.0)
        for key, font in self.fonts.items():
            base = self.BASE.get(key.replace("_me", ""), 9)
            font.configure(size=max(6, round(base * scale)))
        # Max 0.99 keeps the window "layered", which click-through needs.
        self.win.attributes("-alpha", min(0.99, self.cfg.get("opacity", 0.88)))
        pinned = self.cfg.get("pinned", True)
        locked = pinned and self.cfg.get("locked", False)
        self.lock_lbl.configure(text="  🔒 locked" if locked else "")
        self.pin_btn.configure(fg=FG if pinned else "#555b66")
        show = self.cfg.get("show_players", True)
        self.plist.pack_forget()
        self.status_lbl.pack_forget()
        if show:
            self.plist.pack(padx=8, pady=(0, 2))
        if show or self.status_lbl.cget("text").startswith("⚠"):
            self.status_lbl.pack(pady=(0, 4))
        self.compact_btn.configure(text="▾" if show else "▸")
        self.win.update_idletasks()
        if pinned:
            win_set_style(self.win, click_through=locked)
        else:
            win_set_normal(self.win)

    def _keep_on_top(self):
        if not self.win.winfo_exists():
            return
        if not self.hidden and self.cfg.get("pinned", True):
            win_pin_on_top(self.win)     # Roblox can't push it behind
        self.win.after(2000, self._keep_on_top)

    def toggle_hide(self):
        self.hidden = not self.hidden
        if self.hidden:
            # pinned: vanish completely; normal window: minimize to taskbar
            self.win.withdraw() if self.cfg.get("pinned", True) else self.win.iconify()
        else:
            self.win.deiconify()
            self.apply_look()

    def toggle_lock(self):
        if not self.cfg.get("pinned", True):
            return   # click-through only makes sense when it's on top of the game
        self.cfg["locked"] = not self.cfg.get("locked", False)
        self.apply_look()
        save_config(self.cfg)

    def toggle_pin(self):
        pinned = not self.cfg.get("pinned", True)
        self.cfg["pinned"] = pinned
        save_config(self.cfg)
        w = self.win
        w.withdraw()
        w.overrideredirect(pinned)
        w.attributes("-topmost", pinned)
        w.deiconify()
        self.hidden = False
        self.apply_look()

    def change_scale(self, delta):
        self.cfg["scale"] = round(min(2.0, max(0.5, self.cfg.get("scale", 1.0) + delta)), 2)
        self.apply_look()
        save_config(self.cfg)

    def _on_wheel(self, e):
        self.change_scale(0.1 if e.delta > 0 else -0.1)

    def toggle_players(self):
        self.cfg["show_players"] = not self.cfg.get("show_players", True)
        self.apply_look()
        save_config(self.cfg)

    # -- dragging the overlay ------------------------------------------------
    def _drag_start(self, e):
        self._dx, self._dy = e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y()

    def _drag_move(self, e):
        self.win.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def _drag_end(self, e):
        self.cfg["overlay_pos"] = [self.win.winfo_x(), self.win.winfo_y()]
        save_config(self.cfg)

    # -- buttons ---------------------------------------------------------------
    def reset(self):
        self.stab.reset()
        self._refresh()

    def toggle_pause(self):
        self.scanner.paused = not self.scanner.paused
        self.pause_btn.configure(text="▶" if self.scanner.paused else "⏸")
        self._refresh()

    def _close(self):
        self.scanner.stop()
        self.hotkeys.stop()
        self.win.unbind_all("<MouseWheel>")
        self.win.unbind_all("<Button-4>")
        self.win.unbind_all("<Button-5>")
        self.cfg["overlay_pos"] = [self.win.winfo_x(), self.win.winfo_y()]
        save_config(self.cfg)
        self.win.destroy()

    def setup(self):
        state = {"baseline": dict(self.stab.baseline), "confirmed": dict(self.stab.confirmed),
                 "teams": [list(t) for t in self.teams]}
        self._close()
        self.on_setup(state)

    def quit(self):
        self._close()
        self.root.destroy()

    # -- picking a hard-to-read player's row by hand ---------------------------
    def pick_row(self, player):
        if getattr(self, "_picker", None) is not None and self._picker.winfo_exists():
            self._picker.destroy()
        pop = self._picker = tk.Toplevel(self.win)
        pop.overrideredirect(True)
        pop.attributes("-topmost", True)
        pop.configure(bg=PANEL, highlightthickness=1, highlightbackground=DIM)
        x = self.win.winfo_x() + self.win.winfo_width() + 6
        pop.geometry(f"+{x}+{self.win.winfo_y()}")
        tk.Label(pop, text=f"Which row is {player}?", bg=PANEL, fg=FG,
                 font=(FONT, 10, "bold")).pack(padx=10, pady=(8, 4))
        rows = self.last_unclaimed if time.time() - self.last_unclaimed_time < 6 else []

        def choose(value, sk):
            self.stab.identify(player, value)
            self.scanner.anchors[player] = value
            add_alias(self.cfg, player, sk)
            save_config(self.cfg)
            pop.destroy()
            self._refresh()

        if not rows:
            tk.Label(pop, text="Open the leaderboard, then click the name again.",
                     bg=PANEL, fg=DIM, font=(FONT, 9)).pack(padx=10, pady=4)
        for raw, value, sk in rows[:14]:
            b = tk.Label(pop, text=f"{(raw or '?')[:18]:<18}  {fmt(value)}", bg=BG, fg=FG,
                         font=("Consolas", 10), anchor="w", padx=8, pady=2, cursor="hand2")
            b.pack(fill="x", padx=8, pady=1)
            b.bind("<Button-1>", lambda e, v=value, k=sk: choose(v, k))
        c = tk.Label(pop, text="cancel", bg=PANEL, fg=DIM, font=(FONT, 9), cursor="hand2")
        c.pack(pady=(4, 8))
        c.bind("<Button-1>", lambda e: pop.destroy())
        pop.after(20000, lambda: pop.winfo_exists() and pop.destroy())

    # -- live updates ----------------------------------------------------------
    def _poll(self):
        if not self.win.winfo_exists():
            return
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "readings":
                    found = payload["found"]
                    if found or payload["unclaimed"]:
                        self.last_unclaimed = payload["unclaimed"]
                        self.last_unclaimed_time = time.time()
                    if found:
                        self.last_seen = time.time()
                    for p, v in found.items():
                        self.stab.feed(p, v)
                    for p, sk in payload["learned"].items():
                        add_alias(self.cfg, p, sk)
                    for p, v in self.stab.confirmed.items():
                        self.scanner.anchors[p] = v
                    self.status = "live"
                elif kind == "idle":
                    self.status = "live"
                elif kind == "error":
                    self.status = "error: " + payload[:40]
                elif kind == "hotkey":
                    {"toggle_hide": self.toggle_hide, "toggle_lock": self.toggle_lock,
                     "toggle_pin": self.toggle_pin,
                     "bigger": lambda: self.change_scale(+0.1),
                     "smaller": lambda: self.change_scale(-0.1),
                     "toggle_players": self.toggle_players, "reset": self.hotkey_reset}[payload]()
                elif kind == "hotkey_fail":
                    self.hotkey_warning = "some hotkeys are taken: " + payload
                elif kind == "fatal":
                    messagebox.showerror("Slay Tracker", TESSERACT_HELP)
                    self._close()
                    self.on_setup(None)
                    return
        except queue.Empty:
            pass
        # Players you picked who weren't on screen at START (scrolled out of view):
        # count from the number they had when you picked them, so no slays are missed.
        if not self.hint_baseline_done and time.time() - self.started > 5:
            self.hint_baseline_done = True
            for p, v in self.cfg.get("anchors_hint", {}).items():
                if p in self.player_labels and p not in self.stab.baseline:
                    self.stab.baseline[p] = v
        self.scanner.has_pending = bool(self.stab.pending)
        self._refresh()
        self.win.after(150, self._poll)

    def _refresh(self):
        slays = {p: self.stab.match_slays(p) for p in self.teams[0] + self.teams[1]}
        t1 = sum(v or 0 for p, v in slays.items() if p in self.teams[0])
        t2 = sum(v or 0 for p, v in slays.items() if p in self.teams[1])
        self.s1.configure(text=str(t1))
        self.s2.configure(text=str(t2))
        for p, lbl in self.player_labels.items():
            lbl.configure(text="–" if slays[p] is None else str(slays[p]))

        if t1 == t2:
            self.lead.configure(text="Tied", fg=DIM)
        else:
            leader = 0 if t1 > t2 else 1
            name = self.cfg["team1_name"] if leader == 0 else self.cfg["team2_name"]
            color = (GOOD if leader == self.my_team else T2) if self.my_team is not None else (T1, T2)[leader]
            self.lead.configure(text=f"{name} up by {abs(t1 - t2)}", fg=color)

        old = self.status_lbl.cget("text")
        if self.scanner.paused:
            self.status_lbl.configure(text="paused", fg=DIM)
        elif not self.stab.confirmed:
            self.status_lbl.configure(text="⚠ open the leaderboard to start", fg="#ffb020")
        elif time.time() - self.last_seen > 4 and self.status == "live":
            ago = int(time.time() - self.last_seen)
            ago = f"{ago}s" if ago < 60 else f"{ago // 60}m"
            self.status_lbl.configure(text=f"leaderboard closed · updated {ago} ago", fg=DIM)
        elif self.status.startswith("error"):
            self.status_lbl.configure(text=self.status, fg="#ffb020")
        elif any(v is None for v in slays.values()) and time.time() - self.last_seen <= 4:
            self.status_lbl.configure(text="● live  ·  – = not seen yet: scroll the leaderboard", fg=GOOD)
        elif self.hotkey_warning:
            self.status_lbl.configure(text="● live  ·  " + self.hotkey_warning, fg=GOOD)
        else:
            self.status_lbl.configure(text="● live", fg=GOOD)
        if old.startswith("⚠") != self.status_lbl.cget("text").startswith("⚠"):
            self.apply_look()   # in compact mode, show/hide the warning line


def main():
    root = tk.Tk()
    root.report_callback_exception = _report_error
    SetupWindow(root, fresh=True)
    # open the setup window in the middle of the screen
    root.update_idletasks()
    x = (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2
    y = max(0, (root.winfo_screenheight() - root.winfo_reqheight()) // 3)
    root.geometry(f"+{x}+{y}")
    root.mainloop()


if __name__ == "__main__":
    main()
