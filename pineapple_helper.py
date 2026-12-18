#!/usr/bin/env python3
"""Pineapple Link helper. Run this on the Mac that hosts the games.

It serves the page on 127.0.0.1 only, replays keyboard and mouse input sent by
a paired computer, and opens games from your library. No packages needed.
Stop it with Ctrl+C. To stop remote control at any moment, push the real mouse
into the top-left corner of the screen and hold it there for two seconds.
"""
import argparse, base64, ctypes, ctypes.util, glob, hashlib, hmac, json, math, os, re
import secrets, struct, subprocess, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.expanduser("~/.pineapple-link.json")
GAMES = os.path.join(HERE, "games.json")
ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
PAGES = {"/": "index.html", "/index.html": "index.html"}

KEYS = dict(zip(
    "KeyA KeyS KeyD KeyF KeyH KeyG KeyZ KeyX KeyC KeyV IntlBackslash KeyB KeyQ KeyW KeyE KeyR KeyY KeyT "
    "Digit1 Digit2 Digit3 Digit4 Digit6 Digit5 Equal Digit9 Digit7 Minus Digit8 Digit0 BracketRight KeyO "
    "KeyU BracketLeft KeyI KeyP Enter KeyL KeyJ Quote KeyK Semicolon Backslash Comma Slash KeyN KeyM Period "
    "Tab Space Backquote Backspace".split(), range(0, 52)))
KEYS.update(Escape=53, MetaRight=54, MetaLeft=55, ShiftLeft=56, AltLeft=58, ControlLeft=59, ShiftRight=60,
            AltRight=61, ControlRight=62, NumpadDecimal=65, NumpadMultiply=67, NumpadAdd=69, NumpadDivide=75,
            NumpadEnter=76, NumpadSubtract=78, NumpadEqual=81, Numpad0=82, Numpad1=83, Numpad2=84, Numpad3=85,
            Numpad4=86, Numpad5=87, Numpad6=88, Numpad7=89, Numpad8=91, Numpad9=92, F5=96, F6=97, F7=98, F3=99,
            F8=100, F9=101, F11=103, F10=109, F12=111, Home=115, PageUp=116, Delete=117, F4=118, End=119, F2=120,
            PageDown=121, F1=122, ArrowLeft=123, ArrowRight=124, ArrowDown=125, ArrowUp=126)
MODS = {"Shift": 0x20000, "Control": 0x40000, "Alt": 0x80000, "Meta": 0x100000}


def mod_flag(code):
    return MODS.get(re.sub("(Left|Right)$", "", code), 0)


class Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class Rect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("w", ctypes.c_double), ("h", ctypes.c_double)]


class MacBackend:
    def __init__(self):
        cg = self.cg = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        cf = self.cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        vp, u32, i32, i64 = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int64

        def sig(fn, res, *args):
            fn.restype, fn.argtypes = res, list(args)
        sig(cf.CFRelease, None, vp)
        sig(cg.CGEventCreate, vp, vp)
        sig(cg.CGEventGetLocation, Point, vp)
        sig(cg.CGEventCreateMouseEvent, vp, vp, u32, Point, u32)
        sig(cg.CGEventCreateKeyboardEvent, vp, vp, ctypes.c_uint16, ctypes.c_bool)
        sig(cg.CGEventCreateScrollWheelEvent2, vp, vp, u32, u32, i32, i32, i32)
        sig(cg.CGEventSetIntegerValueField, None, vp, u32, i64)
        sig(cg.CGEventSetFlags, None, vp, ctypes.c_uint64)
        sig(cg.CGEventPost, None, u32, vp)
        sig(cg.CGMainDisplayID, u32)
        sig(cg.CGDisplayBounds, Rect, u32)
        sig(cg.CGPreflightPostEventAccess, ctypes.c_bool)
        sig(cg.CGRequestPostEventAccess, ctypes.c_bool)

    def allowed(self):
        return bool(self.cg.CGPreflightPostEventAccess())

    def ask(self):
        self.cg.CGRequestPostEventAccess()

    def bounds(self):
        r = self.cg.CGDisplayBounds(self.cg.CGMainDisplayID())
        return r.x, r.y, r.w, r.h

    def location(self):
        e = self.cg.CGEventCreate(None)
        p = self.cg.CGEventGetLocation(e)
        self.cf.CFRelease(e)
        return p.x, p.y

    def _post(self, e, flags):
        if e:
            self.cg.CGEventSetFlags(e, flags)
            self.cg.CGEventPost(0, e)
            self.cf.CFRelease(e)

    def key(self, code, down, flags):
        if code.startswith("Arrow"):
            flags |= 0xA00000
        self._post(self.cg.CGEventCreateKeyboardEvent(None, KEYS[code], down), flags)

    def mouse(self, kind, button, x, y, dx, dy, clicks, flags):
        table = {"move": 5, "down": (1, 3, 25)[button], "up": (2, 4, 26)[button], "drag": (6, 7, 27)[button]}
        e = self.cg.CGEventCreateMouseEvent(None, table[kind], Point(x, y), button)
        if e:
            self.cg.CGEventSetIntegerValueField(e, 4, int(dx))
            self.cg.CGEventSetIntegerValueField(e, 5, int(dy))
            if kind in ("down", "up"):
                self.cg.CGEventSetIntegerValueField(e, 1, clicks)
        self._post(e, flags)

    def scroll(self, dx, dy, flags):
        self._post(self.cg.CGEventCreateScrollWheelEvent2(None, 0, 2, dy, dx, 0), flags)


class DryBackend:
    """Prints what it would do. Used for testing with --dry-run."""
    pos = (0.0, 0.0)

    def allowed(self): return True
    def ask(self): pass
    def bounds(self): return 0.0, 0.0, 2560.0, 1440.0
    def location(self): return self.pos
    def key(self, code, down, flags): print("KEY", code, "down" if down else "up", hex(flags), flush=True)

    def mouse(self, kind, button, x, y, dx, dy, clicks, flags):
        self.pos = (x, y)
        print("MOUSE", kind, button, round(x), round(y), int(dx), int(dy), clicks, flush=True)

    def scroll(self, dx, dy, flags): print("SCROLL", dx, dy, flush=True)


def num(v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError("bad number")
    return min(hi, max(lo, v))


class Input:
    def __init__(self, backend):
        self.b, self.keys, self.buttons, self.rest = backend, set(), set(), [0.0, 0.0]
        self.last, self.lock = None, threading.RLock()

    def flags(self):
        f = 0
        for k in self.keys:
            f |= mod_flag(k)
        return f

    def move(self, x, y, dx, dy):
        x0, y0, w, h = self.b.bounds()
        x, y = min(x0 + w - 1, max(x0, x)), min(y0 + h - 1, max(y0, y))
        self.last = (x, y)
        if self.buttons:
            self.b.mouse("drag", min(self.buttons), x, y, dx, dy, 0, self.flags())
        else:
            self.b.mouse("move", 0, x, y, dx, dy, 0, self.flags())

    def absolute(self, p):
        x0, y0, w, h = self.b.bounds()
        x, y = x0 + num(p[0], 0, 1) * w, y0 + num(p[1], 0, 1) * h
        cx, cy = self.b.location()
        self.move(x, y, x - cx, y - cy)

    def handle(self, e):
        with self.lock:
            if "k" in e:
                code, down = e["k"], bool(e.get("d"))
                if code not in KEYS:
                    return
                (self.keys.add if down else self.keys.discard)(code)
                self.b.key(code, down, self.flags())
            elif "m" in e:
                self.absolute(e["m"])
            elif "r" in e:
                self.rest[0] += num(e["r"][0], -2000, 2000)
                self.rest[1] += num(e["r"][1], -2000, 2000)
                dx, dy = int(self.rest[0]), int(self.rest[1])
                self.rest[0] -= dx
                self.rest[1] -= dy
                if dx or dy:
                    cx, cy = self.b.location()
                    self.move(cx + dx, cy + dy, dx, dy)
            elif "b" in e:
                button, down = e["b"], bool(e.get("d"))
                if button not in (0, 1, 2) or isinstance(button, bool):
                    return
                if e.get("at"):
                    self.absolute(e["at"])
                if not down and button not in self.buttons:
                    return
                (self.buttons.add if down else self.buttons.discard)(button)
                x, y = self.b.location()
                self.b.mouse("down" if down else "up", button, x, y, 0, 0, int(num(e.get("n", 1), 1, 3)), self.flags())
            elif "w" in e:
                self.b.scroll(int(-num(e["w"][0], -2000, 2000)), int(-num(e["w"][1], -2000, 2000)), self.flags())

    def release(self):
        with self.lock:
            for code in sorted(self.keys, key=lambda c: bool(mod_flag(c))):
                self.keys.discard(code)
                self.b.key(code, False, self.flags())
            for button in list(self.buttons):
                self.buttons.discard(button)
                x, y = self.b.location()
                self.b.mouse("up", button, x, y, 0, 0, 1, 0)


def load_config():
    try:
        with open(CONFIG) as f:
            code = json.load(f)["code"]
        if re.fullmatch("[%s]{20}" % ALPHABET, code):
            return code
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return new_code()


def new_code():
    code = "".join(secrets.choice(ALPHABET) for _ in range(20))
    fd = os.open(CONFIG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"code": code}, f)
    return code


def load_games():
    games = []
    try:
        with open(GAMES) as f:
            for g in json.load(f):
                name, target = str(g["name"])[:60], str(g["open"])
                if name and target and not target.startswith("-"):
                    games.append((name, target))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError) as e:
        print("Could not read games.json:", e)
    for name in ("Minecraft", "Roblox", "Steam"):
        for folder in ("/Applications", os.path.expanduser("~/Applications")):
            path = os.path.join(folder, name + ".app")
            if os.path.isdir(path):
                games.append((name, path))
                break
    for path in sorted(glob.glob(os.path.expanduser("~/Library/Application Support/Steam/steamapps/appmanifest_*.acf"))):
        try:
            with open(path, errors="replace") as f:
                text = f.read()
            app = re.search(r'"appid"\s+"(\d+)"', text)
            name = re.search(r'"name"\s+"([^"]+)"', text)
            if app and name:
                games.append((name.group(1)[:60], "steam://rungameid/" + app.group(1)))
        except OSError:
            pass
    return games


class App:
    def __init__(self, args):
        self.args = args
        mac = sys.platform == "darwin"
        if not mac and not args.dry_run:
            sys.exit("This helper is for macOS. Use --dry-run to try it elsewhere.")
        self.mac = mac and not args.dry_run
        self.input = Input(MacBackend() if self.mac else DryBackend())
        self.token, self.code, self.games = secrets.token_urlsafe(24), load_config(), load_games()
        self.client, self.awake, self.blocked = None, None, False
        self.hosts = {"127.0.0.1:%d" % args.port, "localhost:%d" % args.port}

    def hello(self):
        return {"t": "hello", "code": self.code, "allowed": self.input.b.allowed(),
                "games": [g[0] for g in self.games]}

    def viewer(self, on):
        self.input.release()
        self.blocked = False
        if self.awake:
            self.awake.terminate()
            self.awake = None
        print("Player connected." if on else "Player disconnected.", flush=True)
        if on and self.mac:
            self.awake = subprocess.Popen(["/usr/bin/caffeinate", "-di", "-w", str(os.getpid())])
            subprocess.Popen(["/usr/bin/osascript", "-e",
                              'display notification "Another computer is connected to this Mac." with title "Pineapple Link"'])

    def message(self, ws, m):
        t = m.get("t")
        if t == "in" and isinstance(m.get("e"), dict):
            if not self.blocked:
                self.input.handle(m["e"])
        elif t == "release":
            self.input.release()
        elif t == "viewer":
            self.viewer(bool(m.get("on")))
        elif t == "unblock":
            self.blocked = False
        elif t == "ask":
            self.input.b.ask()
        elif t == "refresh":
            self.games = load_games()
            ws.send(self.hello())
        elif t == "newcode":
            self.code = new_code()
            ws.send(self.hello())
        elif t == "launch":
            i = m.get("id")
            if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(self.games):
                name, target = self.games[i]
                print("Opening", name, flush=True)
                ok = not self.mac or subprocess.run(["/usr/bin/open", target], timeout=20).returncode == 0
                ws.send({"t": "launched", "name": name, "ok": ok})

    def watch_corner(self):
        since = None
        while True:
            time.sleep(0.25)
            if not self.awake and self.mac or self.blocked:
                since = None
                continue
            x0, y0, _, _ = self.input.b.bounds()
            x, y = self.input.b.location()
            mine = self.input.last and abs(self.input.last[0] - x) < 6 and abs(self.input.last[1] - y) < 6
            if x - x0 > 3 or y - y0 > 3 or mine or self.client is None:
                since = None
            elif since is None:
                since = time.time()
            elif time.time() - since > 2:
                self.blocked, since = True, None
                self.input.release()
                print("Remote control stopped from this Mac.", flush=True)
                self.client and self.client.send({"t": "blocked"})


class Socket:
    def __init__(self, handler):
        self.h, self.lock = handler, threading.Lock()

    def send(self, obj, op=1):
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        n = len(data)
        head = bytes([0x80 | op]) + (bytes([n]) if n < 126 else b"\x7e" + struct.pack(">H", n))
        try:
            with self.lock:
                self.h.wfile.write(head + data)
                self.h.wfile.flush()
        except OSError:
            pass

    def read(self, n):
        data = self.h.rfile.read(n)
        if len(data) < n:
            raise ConnectionError
        return data

    def messages(self):
        while True:
            a, b = self.read(2)
            op, n = a & 15, b & 127
            if n == 126:
                n = struct.unpack(">H", self.read(2))[0]
            if n == 127 or not b & 128 or not a & 128:
                raise ConnectionError
            mask, data = self.read(4), self.read(n)
            data = bytes(c ^ mask[i & 3] for i, c in enumerate(data))
            if op == 8:
                return
            if op == 9:
                self.send(data, 10)
            elif op == 1:
                yield data


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app = None

    def log_message(self, *a): pass

    def refuse(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        app, path = self.app, self.path.split("?")[0]
        if self.headers.get("Host") not in app.hosts:
            return self.refuse(403)
        if path == "/ws":
            return self.socket()
        if path not in PAGES:
            return self.refuse(404)
        with open(os.path.join(HERE, PAGES[path]), "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def socket(self):
        app, key = self.app, self.headers.get("Sec-WebSocket-Key")
        token = self.path.partition("?k=")[2]
        origin = (self.headers.get("Origin") or "").replace("http://", "", 1)
        if not key or origin not in app.hosts or not hmac.compare_digest(token.encode(), app.token.encode()):
            return self.refuse(403)
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.close_connection = True
        self.connection.setsockopt(6, 1, 1)
        ws = Socket(self)
        app.client = ws
        ws.send(app.hello())
        try:
            for raw in ws.messages():
                if app.client is not ws:
                    break
                try:
                    m = json.loads(raw)
                    if isinstance(m, dict):
                        app.message(ws, m)
                except (ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError):
                    pass
        except OSError:
            pass
        if app.client is ws:
            app.client = None
            app.viewer(False)


def main():
    p = argparse.ArgumentParser(description="Pineapple Link helper")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true", help="do not open the page")
    p.add_argument("--dry-run", action="store_true", help="print input instead of replaying it")
    args = p.parse_args()
    app = Handler.app = App(args)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    threading.Thread(target=app.watch_corner, daemon=True).start()
    url = "http://127.0.0.1:%d/#k=%s" % (args.port, app.token)
    print("Pineapple Link helper is running.\nOpen this in Chrome on this Mac:\n  " + url)
    print("Stop remote control: hold the real mouse in the top-left corner for 2 seconds.\nQuit: Ctrl+C", flush=True)
    if not args.no_browser:
        if not (app.mac and subprocess.run(["/usr/bin/open", "-a", "Google Chrome", url]).returncode == 0):
            webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        app.viewer(False)


if __name__ == "__main__":
    main()
