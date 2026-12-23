"""The overlay: slanted plates floating over the game, drawn on two windows (Pane).

Everything between the plates is transparent (a colour key), so there is no window
background. From top to bottom: the header, one plate per player (a click opens their
heroes under it). The effects with their stacks are the second window: attached under the
first until it is dragged away, and hidden on its own. History, settings and the effect
picker take the place of the players while they are open. Every draw lists its clickable boxes in
`hits`. Locked, the window is click-through and never takes focus from the game.
"""
import ctypes, json, os, threading, time, tkinter as tk, tkinter.font as tkfont
from ctypes import wintypes

import netif
from gamedata import EFFECTS, all_effects, effect_key, icon_path
from i18n import LANG_NAMES, LANGS, set_lang, tr
from meter import Meter, history_files, load_fight
from paths import HISTORY, ICONS, SETTINGS
from scale import scaled_png

KEY = "#010203"                                         # the see-through colour
INK, PLATE, PLATE_HI, EDGE = "#0b1110", "#141d1b", "#1f2c28", "#2c3d38"
TEXT, SOFT, MUTE = "#f2f7ee", "#a5b5ac", "#6d7f77"
LIME, CYAN, CORAL, RED = "#c8f031", "#3fd6d0", "#ff6b57", "#f0355a"
PARTY = (CYAN, "#ff9d3c", "#b78cff", "#ff7fb0", "#6aa8ff", "#ffd84a")         # teammates' colours
KIND = {"me": LIME, "party": CYAN, "enemy": CORAL}
HOTKEY = "Ctrl+Shift+M"
SCALE = {"s": 0.85, "m": 1.0, "l": 1.25}
FX_ICON = {"s": 20, "m": 28, "l": 36}                   # an effect icon's pixels at 100%
WIDTH, GAP, SLANT = 384, 4, 9
MAX_PLAYERS, HISTORY_ROWS, PICK_ROWS = 10, 9, 10
G_LOCK, G_RESET, G_FX, G_HIST, G_GEAR, G_CLOSE, G_DOCK = "\uE72E", "\uE72C", "\uE945", "\uE81C", "\uE713", "\uE8BB", "\uE840"

DEFAULTS = dict(lang="en", size="m", opacity=95, exact=False, names=True, auto_open=True, effects=True,
                fx_me=True, fx_party=True, fx_enemy=True, fx_rows=5, fx_names=True, fx_icon=100, boss_mode=True, auto_reset=60,
                fx_pick=[], fx_only=True, boss_timer=True, enemies=3, start_locked=False, iface="all", x=None, y=None,
                fx_x=None, fx_y=None)                  # where the effects are; None: attached under the players
CHOICES = dict(lang=LANGS, size=tuple(SCALE), opacity=tuple(range(40, 101, 5)), fx_rows=tuple(range(2, 13)),
               enemies=tuple(range(7)), fx_icon=range(50, 401),
               auto_reset=(0, 15, 30, 45, 60, 90, 120, 180, 300))


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            saved = json.load(f)
        for k, v in DEFAULTS.items():
            x = saved.get(k, v)
            if k in ("x", "y", "fx_x", "fx_y"):
                s[k] = x if isinstance(x, int) else None
            elif type(x) is type(v) and (k not in CHOICES or x in CHOICES[k]):
                s[k] = x
        s["fx_pick"] = [k for k in s["fx_pick"] if isinstance(k, str)]
    except (OSError, ValueError, AttributeError):
        pass
    return s


def save_settings(s):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
    except OSError:
        pass


def short(n):
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= div:
            return f"{n / div:.2f}{suf}"
    return str(int(n))


def clock(s):
    return f"{int(s) // 60}:{int(s) % 60:02d}"


def mix(a, b, f):
    """Colour f of the way from a to b."""
    ca, cb = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * f) for x, y in zip(ca, cb))


class Native:
    """The window's Win32 side: colour key, opacity, click-through, always on top without
    ever being activated."""
    GWL_EXSTYLE, TRANSPARENT, LAYERED, NOACTIVATE, APPWINDOW, TOOLWINDOW = -20, 0x20, 0x80000, 0x8000000, 0x40000, 0x80

    def __init__(self, root, taskbar=True):
        self.taskbar = taskbar
        u = self.u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_uint]
        u.GetAncestor.restype = ctypes.c_void_p
        u.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        u.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u.SetLayeredWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_ubyte, ctypes.c_uint32]
        root.update_idletasks()
        self.hwnd = u.GetAncestor(root.winfo_id(), 2)                  # GA_ROOT

    def style(self, locked, opacity):
        u, h = self.u, self.hwnd
        old = u.GetWindowLongPtrW(h, self.GWL_EXSTYLE)
        ex = (old | self.LAYERED) & ~self.TRANSPARENT
        ex = (ex | self.APPWINDOW) & ~self.TOOLWINDOW if self.taskbar else (ex | self.TOOLWINDOW) & ~self.APPWINDOW
        if locked:
            ex |= self.TRANSPARENT
        u.SetWindowLongPtrW(h, self.GWL_EXSTYLE, ex)
        r, g, b = (int(KEY[i:i + 2], 16) for i in (1, 3, 5))
        u.SetLayeredWindowAttributes(h, r | g << 8 | b << 16, round(opacity * 2.55), 0x1 | 0x2)   # COLORKEY | ALPHA
        if (old ^ ex) & self.APPWINDOW:                                # the taskbar notices on hide + show
            u.ShowWindow(h, 0)
            u.ShowWindow(h, 4)                                         # SW_SHOWNOACTIVATE
        self.raise_()

    def keyboard(self, on):
        """Let the window be activated (typing in the picker), or not (the game keeps the focus)."""
        ex = self.u.GetWindowLongPtrW(self.hwnd, self.GWL_EXSTYLE)
        self.u.SetWindowLongPtrW(self.hwnd, self.GWL_EXSTYLE, ex & ~self.NOACTIVATE if on else ex | self.NOACTIVATE)

    def visible(self, on):
        self.u.ShowWindow(self.hwnd, 4 if on else 0)                   # SW_SHOWNOACTIVATE / SW_HIDE

    def raise_(self):
        self.u.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)    # TOPMOST; NOSIZE|NOMOVE|NOACTIVATE

    def screen(self):
        """(x, y, w, h) of all monitors together."""
        return tuple(self.u.GetSystemMetrics(i) for i in (76, 77, 78, 79))


def hotkey_thread(events):
    """Ctrl+Shift+M through RegisterHotKey, so it works while the game has focus. Nothing is
    sent to the game."""
    u = ctypes.WinDLL("user32", use_last_error=True)
    if not u.RegisterHotKey(None, 1, 0x2 | 0x4 | 0x4000, ord("M")):    # Ctrl | Shift | no repeat
        events.put(("error", tr("{k} is used by another program", k=HOTKEY)))
        return
    msg = wintypes.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == 0x0312:                                       # WM_HOTKEY
            events.put(("lock", None))


def foreground_thread(natives):
    """Another window came forward: back on top at once. Win32 only, with its own message
    loop: a callback that touched Tk from here would crash Python."""
    proc_t = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_long,
                                ctypes.c_long, ctypes.c_uint, ctypes.c_uint)
    u = natives[0].u
    u.SetWinEventHook.restype = ctypes.c_void_p
    u.SetWinEventHook.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, proc_t] + [ctypes.c_uint] * 3
    proc = proc_t(lambda *_: [n.raise_() for n in natives])                          # referenced while hooked
    u.SetWinEventHook(0x3, 0x3, None, proc, 0, 0, 0)                    # EVENT_SYSTEM_FOREGROUND
    msg = wintypes.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        pass


class Pane:
    """One window: its canvas, clickable boxes, wheel areas (name -> (y0, y1)) and place."""

    def __init__(self, win, taskbar, handle):
        self.win = win
        win.title("Rekkfy")
        try:
            win.iconbitmap(os.path.join(ICONS, "rekkfy.ico"))
        except tk.TclError:
            pass
        win.overrideredirect(True)
        win.config(bg=KEY)
        self.c = tk.Canvas(win, bg=KEY, highlightthickness=0, bd=0)
        self.c.pack(fill="both", expand=True)
        self.native = Native(win, taskbar)
        self.hits, self.sliders, self.areas, self.x, self.y, self.h = [], [], {}, 0, 0, 1
        self.shown = True
        for event, f in handle.items():
            self.c.bind(event, lambda e, f=f: f(self, e))

    def clear(self):
        self.c.delete("all")
        self.hits, self.sliders, self.areas = [], [], {}

    def move(self, x, y):
        self.x, self.y = x, y
        self.win.geometry(f"+{x}+{y}")

    def fit(self, w, h):
        self.h = h
        self.c.config(width=w, height=h)
        self.win.geometry(f"{w}x{h}+{self.x}+{self.y}")

    def show(self, on):
        if on != self.shown:
            self.shown = on
            self.native.visible(on)
            if on:
                self.native.raise_()


class Overlay:
    def __init__(self, meter, events, live=None):
        self.meter, self.events, self.live = meter, events, live
        self.cfg = load_settings()
        self.panel = None                       # None (the fight), "history", "settings" or "pick" (the effects)
        self.fight = None                       # a saved fight on screen
        self.locked = self.cfg["start_locked"]
        self.open_players = set()
        self.colors = {}                        # teammate -> colour, for the fight
        self.fight_id, self.opened = None, False
        self.scroll = {"effects": 0, "history": 0, "pick": 0}
        self.limit = dict(self.scroll)
        self.query, self.seen, self.catalog = "", {}, {}      # picker: search, effects seen (key -> time)
        self.press, self.slide, self.error = None, None, None     # slide: the slider being dragged
        self.order = None                       # picker: where the chosen and seen effects come
        self.images, self.heads, self.after = {}, {}, None
        self.fx_images = 0, {}                  # effect icons in the chosen size: (pixels, {name: image})
        self.tick = 0

        self.root = root = tk.Tk()
        root.report_callback_exception = self.crash
        handle = {"<ButtonPress-1>": self.on_press, "<B1-Motion>": self.on_drag,
                  "<ButtonRelease-1>": self.on_release, "<MouseWheel>": self.on_wheel}
        self.main = self.p = Pane(root, True, handle)       # p: the pane being drawn
        self.fx = Pane(tk.Toplevel(root), False, handle)
        self.panes = (self.main, self.fx)
        root.bind("<Key>", self.on_key)
        x, y = self.cfg["x"], self.cfg["y"]
        self.main.x, self.main.y = (40, 120) if x is None or y is None else (x, y)
        if not self.docked():
            self.fx.x, self.fx.y = self.cfg["fx_x"], self.cfg["fx_y"]
        self.apply()
        threading.Thread(target=hotkey_thread, args=(events,), daemon=True).start()
        threading.Thread(target=foreground_thread, args=([p.native for p in self.panes],), daemon=True).start()

    # ---- state
    def crash(self, *exc):
        import rekkfy
        rekkfy.report_crash(exc)
        self.root.destroy()

    def apply(self):
        """Settings that act on something else than the next draw."""
        s = self.cfg
        set_lang(s["lang"])
        Meter.show_names = s["names"]
        self.meter.boss_mode, self.meter.auto_reset = s["boss_mode"], s["auto_reset"]
        self.k = SCALE[s["size"]]
        fams = set(tkfont.families(self.root))
        cond = next((f for f in ("Bahnschrift SemiBold SemiConden", "Bahnschrift SemiBold SemiCondensed",
                                 "Bahnschrift") if f in fams), "Segoe UI")
        text = "Bahnschrift" if "Bahnschrift" in fams else "Segoe UI"

        def font(family, px, **kw):
            return tkfont.Font(self.root, family=family, size=-max(8, round(px * self.k)), **kw)
        self.f = dict(brand=font(cond, 20, weight="bold", slant="italic"), big=font(cond, 18, weight="bold"),
                      row=font(cond, 15, weight="bold"), text=font(text, 13), small=font(text, 11),
                      timer=font(cond, 25, weight="bold", slant="italic"),
                      stack=font(cond, 19, weight="bold", slant="italic"), icon=font("Segoe MDL2 Assets", 14), tick=font("Segoe MDL2 Assets", 10))
        self.images.clear()
        self.fx_images = 0, {}
        self.style()

    def style(self):
        for p in self.panes:
            p.native.style(self.locked, self.cfg["opacity"])
            p.native.keyboard(p is self.main and self.panel == "pick")
            p.native.visible(p.shown)           # a style change can show a hidden window

    def docked(self):
        return self.cfg["fx_x"] is None or self.cfg["fx_y"] is None

    def dock(self):
        """The effects back under the players."""
        self.cfg.update(fx_x=None, fx_y=None)
        save_settings(self.cfg)

    def set(self, key, value):
        self.cfg[key] = value
        save_settings(self.cfg)
        if key == "iface" and self.live:
            self.live.start(value)
        self.apply()

    def lock(self):
        self.locked = not self.locked
        if self.locked:
            self.show(None)
        self.style()

    def show(self, panel):
        was, self.panel = self.panel, None if self.panel == panel else panel
        if self.panel == "pick":                # the only time Rekkfy takes the keyboard: its search
            self.query, self.scroll["pick"], self.order = "", 0, None
            self.main.native.keyboard(True)
            self.root.focus_force()
        elif was == "pick":
            self.main.native.keyboard(False)

    def pick(self, key):
        picked = self.cfg["fx_pick"]
        self.set("fx_pick", [k for k in picked if k != key] if key in picked else picked + [key])

    def back(self):
        self.show(None)
        self.fight, self.scroll["effects"] = None, 0
        self.open_players.clear()
        self.fight_id = None                    # opens your heroes again

    def reset(self):
        if self.fight:
            return self.back()
        with self.meter.lock:
            self.meter.reset()

    def open_fight(self, name):
        try:
            d = load_fight(os.path.join(HISTORY, name))
            for r in d["players"]:              # the fields the plates are drawn from
                r["name"], r["damage"], r["share"], r["heroes"]
        except (OSError, ValueError, KeyError, TypeError):
            self.error = tr("Could not read that file")
            return
        self.show(None)
        self.fight, self.scroll["effects"], self.error = d, 0, None
        self.open_players = {i for i, r in enumerate(d["players"]) if r.get("me")}

    def close(self):
        save_settings(dict(self.cfg, x=self.main.x, y=self.main.y))
        self.meter.close()
        self.root.destroy()

    # ---- mouse
    def slider_at(self, p, e):
        """(slide to a mouse x, change by a step) of the slider under the mouse, or None."""
        return next((s[4:] for s in p.sliders if s[0] <= e.x < s[2] and s[1] <= e.y < s[3]), None)

    def on_press(self, p, e):
        s = self.slider_at(p, e)
        if s:
            self.slide = s[0]
            self.slide(e.x)
            return self.draw()
        self.press = (e.x_root, e.y_root, p.x, p.y, e.y < self.px(38 if p is self.main else 26), False)

    def on_drag(self, p, e):
        if self.slide:
            self.slide(e.x)
            return self.draw()
        if self.press:
            x0, y0, wx, wy, head, moved = self.press
            dx, dy = e.x_root - x0, e.y_root - y0
            if head and (moved or abs(dx) + abs(dy) > 4):
                self.press = (x0, y0, wx, wy, head, True)
                p.move(wx + dx, wy + dy)
                if p is self.fx:                 # dragged away: on its own from now on
                    self.cfg.update(fx_x=p.x, fx_y=p.y)
                elif self.docked():
                    self.fx.move(p.x, p.y + p.h)

    def on_release(self, p, e):
        if self.slide:
            self.slide = None
            save_settings(self.cfg)
            return self.draw()
        moved = self.press and self.press[5]
        self.press = None
        if moved:
            self.cfg.update(x=self.main.x, y=self.main.y)
            save_settings(self.cfg)
            return
        for x0, y0, x1, y1, cmd in reversed(p.hits):
            if x0 <= e.x < x1 and y0 <= e.y < y1:
                self.error = None
                cmd()
                if self.root.children:           # not closed by it
                    self.draw()
                return

    def on_wheel(self, p, e):
        s = self.slider_at(p, e)
        if s:
            s[1](1 if e.delta > 0 else -1)
            save_settings(self.cfg)
            return self.draw()
        for name, (y0, y1) in list(p.areas.items()):
            if y0 <= e.y < y1:
                self.scroll[name] = max(0, min(self.limit[name], self.scroll[name] + (-1 if e.delta > 0 else 1)))
                self.draw()

    def on_key(self, e):
        if self.panel != "pick":
            return
        if e.keysym in ("Escape", "Return"):
            self.show(None)
        elif e.keysym == "BackSpace":
            self.query = self.query[:-1]
        elif e.char and e.char.isprintable() and len(self.query) < 40:
            self.query += e.char
        else:
            return
        self.scroll["pick"] = 0
        self.draw()

    # ---- drawing helpers (on the pane being drawn)
    @property
    def c(self):
        return self.p.c

    def px(self, v):
        return round(v * self.k)

    def plate(self, x0, y0, x1, y1, fill, slant=SLANT, **kw):
        s = self.px(slant) * (y1 - y0) / self.px(34)
        self.c.create_polygon(x0 + s, y0, x1, y0, x1 - s, y1, x0, y1, fill=fill, **kw)

    def text(self, x, y, s, font="text", fill=TEXT, anchor="w"):
        self.c.create_text(x, y, text=s, font=self.f[font], fill=fill, anchor=anchor)
        return self.f[font].measure(s)

    def fit(self, s, font, width):
        f = self.f[font]
        if f.measure(s) <= width:
            return s
        while s and f.measure(s + "…") > width:
            s = s[:-1]
        return s.rstrip() + "…" if s else ""

    def image(self, kind, name):
        key = kind, name
        if key not in self.images:
            p = icon_path(kind, name, self.cfg["size"]) if name else None
            try:
                self.images[key] = tk.PhotoImage(file=p) if p else None
            except tk.TclError:
                self.images[key] = None
        return self.images[key]

    def fx_size(self):
        """The pixels of an effect icon."""
        return round(FX_ICON[self.cfg["size"]] * self.cfg["fx_icon"] / 100)

    def fx_image(self, name):
        """An effect's icon in the chosen size, scaled from the 64-pixel one."""
        n = self.fx_size()
        if not name or n == FX_ICON[self.cfg["size"]]:
            return self.image("effect", name)
        if self.fx_images[0] != n:
            self.fx_images = n, {}
        images = self.fx_images[1]
        if name not in images:
            p = icon_path("effect", name, "x")
            data = scaled_png(p, n) if p else None
            images[name] = tk.PhotoImage(data=data) if data else self.image("effect", name)
        return images[name]

    def hit(self, x0, y0, x1, y1, cmd):
        self.p.hits.append((x0, y0, x1, y1, cmd))

    def num(self, n):
        return f"{int(n):,}" if self.cfg["exact"] else short(n)

    # ---- drawing
    def draw(self):
        self.p = self.main
        self.p.clear()
        W = self.px(WIDTH)
        if self.fight:
            d = self.fight
            dur, rows = d.get("duration", 0), [dict(r, aid=i) for i, r in enumerate(d["players"])]
        else:
            fid, dur, rows = self.meter.snapshot()
            if fid != self.fight_id:                       # a new fight
                self.fight_id, self.opened = fid, False
                self.colors.clear()
                self.open_players.clear()
            me = next((r["aid"] for r in rows if r["me"]), None)
            if me is not None and not self.opened:         # once per fight: closed by you, it stays closed
                self.opened = True
                if self.cfg["auto_open"]:
                    self.open_players.add(me)
        y = self.header(W, dur, sum(r["damage"] for r in rows))
        if self.error:
            y = self.notice(W, y, self.error, CORAL)
        if self.panel == "history":
            y = self.draw_history(W, y)
        elif self.panel == "settings":
            y = self.draw_settings(W, y)
        elif self.panel == "pick":
            y = self.draw_picker(W, y)
        else:
            if self.fight:
                y = self.banner(W, y)
            else:
                y = self.draw_enemies(W, y)
                if self.cfg["boss_timer"]:
                    y = self.draw_boss(W, y)
            y = self.players(W, y, rows)
        docked = self.docked()
        self.main.fit(W, y + self.px(4) if docked else y)
        # attached, the effects make room for an open panel (but show what a slider does); on their own they stay
        show = self.cfg["effects"] and not (docked and self.panel and not self.slide)
        if show:
            self.p = self.fx
            self.p.clear()
            y = self.draw_effects(W, 0)
            if docked:
                self.fx.x, self.fx.y = self.main.x, self.main.y + self.main.h
            self.fx.fit(W, y)
        self.fx.show(show)

    def header(self, W, dur, total):
        P, h = self.px, self.px(38)
        mid = h // 2
        self.plate(0, 0, W, h, INK)
        tag = self.f["brand"].measure("REKKFY") + P(30)
        self.plate(0, 0, tag, h, LIME)
        self.text(tag // 2, mid, "REKKFY", "brand", INK, "center")
        live = self.meter.packets and time.time() - self.meter.last_packet < 10
        x = tag + P(10)
        ok = live and self.meter.key.confirmed is not None
        r = P(3)
        self.c.create_rectangle(x - r, mid - r, x + r, mid + r, width=0, fill=LIME if ok else "#f2b632")
        x += P(10)
        x += self.text(x, mid, clock(dur), "big") + P(9)
        if self.locked:
            self.text(W - P(18), mid, self.num(total) if total else "", "big", SOFT, "e")
            self.text(x, mid + 1, self.fit(f"{HOTKEY} · {tr('unlock')}", "small", P(134)), "small", MUTE)
            return h + P(GAP)
        bx = W - P(20)
        for glyph, cmd, on in ((G_CLOSE, self.close, False), (G_LOCK, self.lock, False),
                               (G_GEAR, lambda: self.show("settings"), self.panel == "settings"),
                               (G_HIST, lambda: self.show("history"), self.panel == "history" or bool(self.fight)),
                               (G_FX, lambda: self.set("effects", not self.cfg["effects"]), self.cfg["effects"]),
                               (G_RESET, self.reset, False)):
            self.text(bx, mid, glyph, "icon", LIME if on else SOFT, "center")
            self.hit(bx - P(12), 0, bx + P(12), h, cmd)
            bx -= P(24)
        if total:
            room = bx + P(8) - x
            for s in (self.num(total), short(total)):
                if self.f["text"].measure(s) <= room:
                    self.text(x, mid + 1, s, "text", SOFT)
                    break
        return h + P(GAP)

    def notice(self, W, y, s, color=SOFT):
        h = self.px(30)
        self.plate(0, y, W, y + h, PLATE)
        self.text(self.px(18), y + h // 2, self.fit(s, "text", W - self.px(36)), "text", color)
        return y + h + self.px(GAP)

    def banner(self, W, y):
        P, h, d = self.px, self.px(30), self.fight
        self.plate(0, y, W, y + h, PLATE_HI)
        back = "‹ " + tr("Back to live")
        bw = self.f["row"].measure(back) + P(26)
        self.plate(W - bw, y, W, y + h, LIME)
        self.text(W - bw // 2, y + h // 2, back, "row", INK, "center")
        self.hit(W - bw, y, W, y + h, self.back)
        self.text(P(18), y + h // 2, self.fit(f"{d.get('name', '')}  {d.get('started', '')[5:16]}", "text",
                                              W - bw - P(26)))
        return y + h + P(GAP)

    def draw_enemies(self, W, y):
        """The HP bars of the enemies being fought: name, HP left of its full HP, and %."""
        P, h = self.px, self.px(34)
        for e in self.meter.enemy_bars(self.cfg["enemies"]) if self.cfg["enemies"] else ():
            mid, frac = y + h // 2, 0 if e["dead"] or not e["reported"] else min(1, e["hp"] / e["full"])
            self.plate(0, y, W, y + h, mix(INK, RED, 0.1))
            if frac:
                self.plate(0, y, max(P(12), W * frac), y + h, mix(PLATE, RED, 0.55))
            x = W - P(16)
            if e["dead"] or not e["reported"]:
                s = tr("defeated") if e["dead"] else tr("HP not reported")
                self.text(x, mid, s, "small", SOFT, "e")
                x -= self.f["small"].measure(s) + P(8)
            else:
                pct = 100 * frac
                self.text(x, mid, f"{pct:.1f}%" if pct < 10 else f"{pct:.0f}%", "row", TEXT, "e")
                x -= self.f["row"].measure("100%") + P(8)
                s = f"{self.num(e['hp'])} / {self.num(e['full'])}"
                self.text(x, mid, s, "small", TEXT, "e")
                x -= self.f["small"].measure(s) + P(8)
            self.text(P(18), mid, self.fit(e["name"], "row", x - P(18)), "row", SOFT if e["dead"] else TEXT)
            y += h + P(3)
        return y

    def draw_boss(self, W, y):
        """The guild boss's ultimate charging, or its stun; dim while neither is on, so the
        rows under it stay where they are."""
        b = self.meter.boss_timer()
        if b is None:
            return y
        P, h, (state, left, total) = self.px, self.px(36), b
        mid = y + h // 2
        col = {"ult": CORAL, "held": "#b78cff", "stun": LIME, "idle": MUTE}[state]
        self.plate(0, y, W, y + h, PLATE if state != "idle" else INK)
        label = tr({"stun": "Stunned", "held": "Held by Shutdown"}.get(state, "Ultimate")).upper()
        if state == "idle":
            self.text(P(22), mid, label, "row", MUTE)
            self.text(W - P(20), mid, "–", "stack", MUTE, "e")
            return y + h + P(GAP)
        close = state == "ult" and left <= 5                     # the last seconds: the whole plate lit
        self.plate(0, y, W if close else max(P(24), W * min(1, left / total)), y + h,
                   col if close and self.tick % 2 else mix(PLATE, col, 0.75 if close else 0.45))
        ink = INK if close and self.tick % 2 else TEXT
        self.text(P(22), mid, label, "big", ink)
        self.text(W - P(20), mid, f"{left:.1f}", "timer", ink, "e")
        return y + h + P(GAP)

    def color(self, r):
        if r.get("me"):
            return LIME
        key = r["aid"], bool(self.fight)
        return self.colors.setdefault(key, PARTY[len(self.colors) % len(PARTY)])

    def players(self, W, y, rows):
        P = self.px
        if not rows:
            waiting = not self.meter.packets or time.time() - self.meter.last_packet > 10
            return self.notice(W, y, tr("Waiting for game traffic") if waiting else tr("Waiting for combat"))
        top = rows[0]["damage"] or 1
        for rank, r in enumerate(rows[:MAX_PLAYERS], 1):
            h, col, aid = P(34), self.color(r), r["aid"]
            mid = y + h // 2 - P(1)
            self.plate(0, y, W, y + h, PLATE)
            fw = max(P(24), W * r["damage"] / top)
            self.plate(0, y, fw, y + h, mix(PLATE, col, 0.24))
            s = P(SLANT) * P(3) / h                          # the bright edge follows the slant
            self.c.create_polygon(s, y + h - P(3), fw - P(SLANT) + s, y + h - P(3), fw - P(SLANT), y + h, 0, y + h,
                                  fill=col)
            self.text(P(22), mid, str(rank), "stack", col, "center")
            pct = f"{r['share']:.1f}%"
            x = W - P(16)
            self.text(x, mid, pct, "text", SOFT, "e")
            x -= self.f["text"].measure("100.0%") + P(8)
            val = self.num(r["damage"])
            self.text(x, mid, val, "row", TEXT, "e")
            x -= self.f["row"].measure(val) + P(8)
            self.text(P(38), mid, self.fit(r["name"], "row", x - P(38)), "row", LIME if r.get("me") else TEXT)
            self.hit(0, y, W, y + h, lambda a=aid: self.open_players.symmetric_difference_update({a}))
            y += h + P(3)
            if aid in self.open_players:
                for hero in r["heroes"]:
                    y = self.hero(W, y, hero, col)
                y += P(2)
        return y

    def hero(self, W, y, hero, col):
        P, x0 = self.px, self.px(26)
        h, img = P(30), self.image("hero", hero["name"].lower())
        mid = y + h // 2
        self.plate(x0, y, W, y + h, INK)
        self.plate(x0, y, x0 + max(P(12), (W - x0) * hero["share"] / 100), y + h, mix(INK, col, 0.2))
        if img:
            self.c.create_image(x0 + P(26), mid, image=img)
        x = W - P(16)
        self.text(x, mid, f"{hero['share']:.1f}%", "small", SOFT, "e")
        x -= self.f["text"].measure("100.0%") + P(8)
        val = self.num(hero["damage"])
        self.text(x, mid, val, "text", TEXT, "e")
        name = tr("Other") if hero["name"] == "Other" else hero["name"]
        self.text(x0 + P(48), mid, self.fit(name, "text", x - self.f["text"].measure(val) - x0 - P(56)), "text", SOFT)
        return y + h + P(2)

    # ---- effects
    def wanted(self, key):
        return not self.cfg["fx_only"] or not self.cfg["fx_pick"] or key in self.cfg["fx_pick"]

    def effect_groups(self):
        """[(target name, kind, [tile])]: a tile has name, icon, stacks, sub (its second line) and
        frac (time left, 0-1, None: no bar)."""
        out = []
        if self.fight:
            groups = {}
            for e in self.fight.get("effects", ()):
                if not self.wanted(effect_key(e["id"]) if e.get("id") in EFFECTS["en"] else ""):
                    continue
                tile = dict(name=e["name"], icon=e.get("icon"), stacks=e["max_stacks"], frac=None,
                            sub=tr("applied {n}×", n=e["applied"]) + " · " + ", ".join(e["by"]))
                groups.setdefault((e["target"], e["target_type"]), []).append(tile)
            out = [(name, kind, tiles) for (name, kind), tiles in groups.items()]
        else:
            for g in self.meter.effects(self.cfg["fx_pick"]):
                tiles = []
                for r in g["rows"]:
                    self.seen[r["key"]] = time.time()
                    if not self.wanted(r["key"]):
                        continue
                    left = "∞" if r["left"] is None else f"{r['left']:.1f}s"
                    if r["peak"] > r["stacks"]:
                        left += f" · max {r['peak']}"
                    tiles.append(dict(name=r["name"], icon=r["icon"], stacks=r["stacks"], sub=f"{left} · {r['by']}",
                                      frac=None if not r["total"] else max(0, min(1, r["left"] / r["total"]))))
                if tiles:
                    out.append((g["name"], g["kind"], tiles))
        return [g for g in out if self.cfg["fx_" + g[1]]]

    def draw_effects(self, W, y):
        P, h = self.px, self.px(26)
        groups, y0 = self.effect_groups(), y
        self.plate(0, y, W, y + h, INK)
        self.text(P(18), y + h // 2, tr("Effects").upper(), "row", TEXT)
        x = W - P(17)
        for glyph, cmd in [(G_CLOSE, lambda: self.set("effects", False))] + \
                ([] if self.docked() else [(G_DOCK, self.dock)]):
            if not self.locked:
                self.text(x, y + h // 2, glyph, "tick", SOFT, "center")
                self.hit(x - P(9), y, x + P(9), y + h, cmd)
                x -= P(18)
        x += P(7) if not self.locked else P(11)
        for kind, label in (("enemy", "Enemies"), ("party", "Party"), ("me", "You")):
            on, s = self.cfg["fx_" + kind], tr(label)
            w = self.f["small"].measure(s) + P(22)
            self.plate(x - w, y + P(4), x, y + h - P(4), KIND[kind] if on else PLATE_HI)
            self.text(x - w // 2, y + h // 2, s, "small", INK if on else MUTE, "center")
            self.hit(x - w, y, x, y + h, lambda k=kind: self.set("fx_" + k, not self.cfg["fx_" + k]))
            x -= w + P(1)
        n = len(self.cfg["fx_pick"]) if self.cfg["fx_only"] else 0
        s = (tr("{n} chosen", n=n) if n else tr("Choose")) + " ▾"
        x0 = P(18) + self.f["row"].measure(tr("Effects").upper()) + P(8)
        w = min(self.f["small"].measure(s) + P(22), x - x0 - P(4))
        self.plate(x0, y + P(4), x0 + w, y + h - P(4), TEXT if n else PLATE_HI)
        self.text(x0 + w // 2, y + h // 2, self.fit(s, "small", w - P(14)), "small", INK if n else SOFT, "center")
        self.hit(x0, y, x0 + w, y + h, lambda: self.show("pick"))
        y += h + P(3)
        # two tiles side by side, or one when big icons leave no room for the text
        room = (W - P(2)) // 2 - P(34) - self.fx_size() - P(18)
        cols = 2 if room >= P(80 if self.cfg["fx_names"] else 56) else 1
        th = max(P(38 if self.cfg["fx_names"] else 26), self.fx_size() + P(10))
        lines = []
        for name, kind, tiles in groups:
            lines.append((name, kind, None))
            lines += [(name, kind, tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
        if not lines:
            if not any(self.cfg["fx_" + k] for k in KIND):
                return self.notice(W, y, tr("You, Party and Enemies are all off"), MUTE)
            return self.notice(W, y, tr("None of the chosen effects") if n else tr("No effects in this fight")
                               if self.fight else tr("No effects right now"), MUTE)
        want = self.cfg["fx_rows"]

        def shown(start):
            """End of the lines that fit from start: want rows of tiles."""
            n, i = 0, start
            while i < len(lines) and (lines[i][2] is None or n < want):
                n += lines[i][2] is not None
                i += 1
            while i > start + 1 and lines[i - 1][2] is None:         # no heading alone at the end
                i -= 1
            return i
        last = 0
        while shown(last) < len(lines):
            last += 1
        self.limit["effects"] = last
        at = self.scroll["effects"] = min(self.scroll["effects"], last)
        end = shown(at)
        for i, (name, kind, tiles) in enumerate(lines[at:end]):
            if tiles is None or i == 0:                              # a scrolled group keeps its name
                hh = P(20)
                self.plate(0, y, W * 0.62, y + hh, PLATE_HI)
                self.plate(0, y, P(14), y + hh, KIND[kind], slant=SLANT)
                self.text(P(22), y + hh // 2, self.fit(name, "small", W * 0.62 - P(34)), "small", KIND[kind])
                y += hh + P(2)
            if tiles:
                tw = (W - P(2)) // 2 if cols == 2 else W
                for j, t in enumerate(tiles):
                    self.tile(j * (tw + P(2)), y, tw, th, t, KIND[kind])
                y += th + P(2)
        if last:
            y = self.scrollbar(W, y, at / last)
        self.p.areas["effects"] = (y0, y)
        return y

    def scrollbar(self, W, y, f):
        """Where the wheel is in a list (0-1)."""
        P, hh = self.px, self.px(18)
        self.plate(W * 0.3, y, W * 0.7, y + hh, INK)
        x0, x1 = W * 0.34, W * 0.66
        self.c.create_rectangle(x0, y + hh // 2 - 1, x1, y + hh // 2 + 1, width=0, fill=EDGE)
        kx = x0 + (x1 - x0 - P(24)) * f
        self.c.create_rectangle(kx, y + hh // 2 - P(2), kx + P(24), y + hh // 2 + P(2), width=0, fill=SOFT)
        return y + hh + P(2)

    def tile(self, x, y, w, h, t, col):
        P, n = self.px, self.fx_size()
        slant = SLANT * min(1, P(38) / h)                            # a tall tile leans no further
        self.plate(x, y, x + w, y + h, PLATE, slant)
        img = self.fx_image(t["icon"])
        if img:
            self.c.create_image(x + P(12) + n // 2, y + h // 2 - P(1), image=img)
        else:
            self.text(x + P(12) + n // 2, y + h // 2, t["name"][:2].upper(), "row", MUTE, "center")
        stacked = t["stacks"] > 1                                    # the stacks: the loudest thing on it
        bw = max(P(34), self.f["stack"].measure(str(t["stacks"])) + P(18))
        self.plate(x + w - bw, y, x + w, y + h, col if stacked else PLATE_HI, slant)
        self.text(x + w - bw // 2, y + h // 2, str(t["stacks"]), "stack", INK if stacked else MUTE, "center")
        tx, mid, room = x + P(17) + n, y + h // 2, w - bw - P(18) - n
        if self.cfg["fx_names"]:
            self.text(tx, mid - P(6), self.fit(t["name"], "small", room), "small", TEXT)
            self.text(tx, mid + P(7), self.fit(t["sub"], "small", room), "small", MUTE)
        else:
            self.text(tx, mid, self.fit(t["sub"], "small", room), "small", SOFT)
        if t["frac"] is not None:
            bar = (w - bw) * t["frac"]
            self.c.create_rectangle(x, y + h - P(2), x + bar, y + h, width=0, fill=col)

    def draw_picker(self, W, y):
        """Every effect of the game: the chosen ones first, then those seen since the start,
        newest first, then by name. Typing filters by name (in either language)."""
        P, h, cfg, y0 = self.px, self.px(30), self.cfg, y
        picked = cfg["fx_pick"]
        self.plate(0, y, W, y + h, INK)
        self.text(P(18), y + h // 2, self.fit(tr("Choose effects").upper(), "row", W * 0.4), "row")
        x = W
        for s, fill, ink, cmd in ((tr("Done"), LIME, INK, lambda: self.show(None)),
                                  (tr("Clear"), PLATE_HI, SOFT if picked else MUTE, lambda: self.set("fx_pick", [])),
                                  (tr("Only chosen"), TEXT if cfg["fx_only"] else PLATE_HI,
                                   INK if cfg["fx_only"] else MUTE, lambda: self.set("fx_only", not cfg["fx_only"]))):
            w = self.f["small"].measure(s) + P(22)
            self.plate(x - w, y + P(3), x, y + h - P(3), fill)
            self.text(x - w // 2, y + h // 2, s, "small", ink, "center")
            self.hit(x - w, y, x, y + h, cmd)
            x -= w + P(1)
        y += h + P(3)
        self.plate(0, y, W, y + h, PLATE_HI)
        self.text(P(18), y + h // 2, "\uE721", "icon", LIME)
        s = self.fit(self.query, "text", W - P(130)) or tr("Type to search")
        w = self.text(P(42), y + h // 2, s, "text", TEXT if self.query else MUTE)
        if self.query and self.tick % 4 < 2:
            self.c.create_rectangle(P(44) + w, y + P(8), P(45) + w, y + h - P(8), width=0, fill=LIME)
        self.text(W - P(18), y + h // 2, tr("{n} chosen", n=len(picked)), "small", SOFT, "e")
        y += h + P(3)
        q = self.query.strip().lower()
        code = cfg["lang"]
        if code not in self.catalog:
            self.catalog[code] = all_effects(code)
        items = [e for e in self.catalog[code] if q in e[1].lower() or q in e[2].lower()]
        if self.order is None:                                       # kept while open: a click moves nothing
            self.order = {k: (0, i) for i, k in enumerate(picked)}
            for i, k in enumerate(sorted(self.seen, key=self.seen.get, reverse=True)):
                self.order.setdefault(k, (1, i))
        items.sort(key=lambda e: self.order.get(e[0], (2, 0)))
        if not items:
            return self.notice(W, y, tr("No effects found"), MUTE)
        total = (len(items) + 1) // 2
        last = self.limit["pick"] = max(0, total - PICK_ROWS)
        at = self.scroll["pick"] = min(self.scroll["pick"], last)
        tw, hh = (W - P(2)) // 2, P(32)
        for i, (key, name, _, icon) in enumerate(items[at * 2:(at + PICK_ROWS) * 2]):
            x, on = (i % 2) * (tw + P(2)), key in picked
            ty = y + i // 2 * (hh + P(2))
            self.plate(x, ty, x + tw, ty + hh, mix(PLATE, LIME, 0.25) if on else PLATE)
            img = self.image("effect", icon)
            if img:
                self.c.create_image(x + P(26), ty + hh // 2, image=img)
            self.text(x + P(45), ty + hh // 2, self.fit(name, "small", tw - P(72)), "small", TEXT if on else SOFT)
            self.plate(x + tw - P(20), ty, x + tw, ty + hh, LIME if on else PLATE_HI)
            if on:
                self.text(x + tw - P(10), ty + hh // 2, "\uE73E", "tick", INK, "center")
            self.hit(x, ty, x + tw, ty + hh, lambda k=key: self.pick(k))
        y += min(PICK_ROWS, total) * (hh + P(2))
        if last:
            y = self.scrollbar(W, y, at / last)
        self.p.areas["pick"] = (y0, y)
        return y

    # ---- history
    def fight_head(self, name):
        """(name, when, duration, damage) of a history file, read once."""
        if name not in self.heads:
            try:
                d = load_fight(os.path.join(HISTORY, name))
                self.heads[name] = d["name"], d["started"][5:16], d["duration"], d["damage"]
            except (OSError, ValueError, KeyError, TypeError):
                self.heads[name] = name, "", 0, 0
        return self.heads[name]

    def draw_history(self, W, y):
        P, h, y0 = self.px, self.px(30), y
        files = history_files(HISTORY)
        self.plate(0, y, W, y + h, INK)
        self.text(P(18), y + h // 2, f"{tr('History').upper()}  {len(files) or ''}", "row")
        s = tr("Open folder")
        bw = self.f["small"].measure(s) + P(26)
        self.plate(W - bw, y, W, y + h, PLATE_HI)
        self.text(W - bw // 2, y + h // 2, s, "small", LIME, "center")
        self.hit(W - bw, y, W, y + h, self.open_folder)
        y += h + P(3)
        if not files:
            return self.notice(W, y, tr("No saved fights yet"), MUTE)
        self.limit["history"] = max(0, len(files) - HISTORY_ROWS)
        at = self.scroll["history"] = min(self.scroll["history"], self.limit["history"])
        for name in files[at:at + HISTORY_ROWS]:
            title, when, dur, dmg = self.fight_head(name)
            self.plate(0, y, W, y + h, PLATE)
            val = short(dmg)
            self.text(W - P(16), y + h // 2, val, "row", LIME, "e")
            info = f"{when}  {clock(dur)}"
            x = W - P(16) - self.f["row"].measure("888.88M") - P(10)
            self.text(x, y + h // 2, info, "small", MUTE, "e")
            self.text(P(18), y + h // 2, self.fit(title, "text", x - self.f["small"].measure(info) - P(28)), "text")
            self.hit(0, y, W, y + h, lambda n=name: self.open_fight(n))
            y += h + P(2)
        self.p.areas["history"] = (y0, y)
        return y

    def open_folder(self):
        os.makedirs(HISTORY, exist_ok=True)
        os.startfile(HISTORY)

    # ---- settings
    def draw_settings(self, W, y):
        P, h, cfg = self.px, self.px(28), self.cfg
        ifaces = ["all"] + list(dict.fromkeys(n for n, _ in netif.adapters()))
        if cfg["iface"] not in ifaces:
            ifaces.append(cfg["iface"])
        off = tr("Off")
        rows = [("Language", "lang", LANGS, LANG_NAMES.get),
                ("Size", "size", CHOICES["size"], lambda v: tr({"s": "Small", "m": "Medium", "l": "Large"}[v])),
                ("Opacity", "opacity", CHOICES["opacity"], lambda v: f"{v}%"),
                ("Exact numbers", "exact", None, None), ("Player names", "names", None, None),
                ("Open my heroes at the start", "auto_open", None, None),
                ("Enemy HP bars", "enemies", CHOICES["enemies"], lambda v: str(v) if v else off),
                ("Akumu ultimate and stun", "boss_timer", None, None),
                ("Effect rows", "fx_rows", CHOICES["fx_rows"], str),
                ("Effect names", "fx_names", None, None),
                ("Effect icon size", "fx_icon", CHOICES["fx_icon"], None),
                ("Boss kill ends the fight", "boss_mode", None, None),
                ("Reset after idle", "auto_reset", CHOICES["auto_reset"], lambda v: f"{v} s" if v else off),
                ("Start locked", "start_locked", None, None),
                ("Network adapter", "iface", ifaces, lambda v: tr("All") if v == "all" else v)]
        self.plate(0, y, W, y + h, INK)
        self.text(P(18), y + h // 2, tr("Settings").upper(), "row")
        y += h + P(3)
        for label, key, options, show in rows:
            mid, val = y + h // 2, cfg[key]
            self.plate(0, y, W, y + h, PLATE)
            if options is None:
                w = P(48)
                x = W - P(12)
                self.plate(x - w, y + P(5), x, y + h - P(5), LIME if val else PLATE_HI)
                self.text(x - w // 2, mid, tr("On") if val else off, "small", INK if val else MUTE, "center")
                self.hit(0, y, W, y + h, lambda k=key: self.set(k, not self.cfg[k]))
                x -= w
            elif show is None:
                x = self.slider(W, y, h, key, options)
            else:
                i, n, x = list(options).index(val), len(options), W - P(20)
                w = P(132)
                self.text(x, mid, "›", "big", LIME, "center")
                self.text(x - w, mid, "‹", "big", LIME, "center")
                self.text(x - w // 2, mid, self.fit(show(val), "text", w - P(24)), "text", TEXT, "center")
                self.hit(x - w // 2, y, W, y + h, lambda k=key, v=options[(i + 1) % n]: self.set(k, v))
                self.hit(x - w - P(12), y, x - w // 2, y + h, lambda k=key, v=options[(i - 1) % n]: self.set(k, v))
                x -= w + P(8)
            self.text(P(18), mid, self.fit(tr(label), "text", x - P(26)), "text", SOFT)
            y += h + P(2)
        return y

    def slider(self, W, y, h, key, options):
        """A slider over a range of whole %: drag it, or 1 % at a time with the wheel. Returns its left end."""
        P, mid, lo, hi = self.px, y + h // 2, options[0], options[-1]
        x1 = W - P(20) - self.f["text"].measure(f"{hi}%") - P(12)
        x0 = x1 - P(150)
        kx = x0 + (x1 - x0) * (self.cfg[key] - lo) / (hi - lo)
        self.c.create_rectangle(x0, mid - P(2), x1, mid + P(2), width=0, fill=EDGE)
        self.c.create_rectangle(x0, mid - P(2), kx, mid + P(2), width=0, fill=LIME)
        self.plate(kx - P(6), mid - P(8), kx + P(6), mid + P(8), TEXT)
        self.text(W - P(20), mid, f"{self.cfg[key]}%", "text", TEXT, "e")

        def put(v):
            self.cfg[key] = max(lo, min(hi, round(v)))
        self.p.sliders.append((x0 - P(8), y, W, y + h, lambda x: put(lo + (hi - lo) * (x - x0) / (x1 - x0)),
                               lambda step: put(self.cfg[key] + step)))
        return x0 - P(8)

    # ---- loop
    def refresh(self):
        while not self.events.empty():
            kind, val = self.events.get()
            if kind == "lock":
                self.lock()
            else:
                self.error = val
        self.meter.check_idle()
        if self.tick % 4 == 0:                                       # every second: on top, on a screen
            sx, sy, sw, sh = self.main.native.screen()
            for p in self.panes:
                p.native.raise_()
                if not self.press:
                    p.x = max(sx, min(p.x, sx + sw - self.px(120)))
                    p.y = max(sy, min(p.y, sy + sh - self.px(40)))
        self.tick += 1
        self.draw()
        self.after = self.root.after(250, self.refresh)

    def run(self):
        self.refresh()
        self.root.mainloop()
