#!/usr/bin/env python3
"""Pineapple Link check-in service. Optional. An admin installs it on the host Mac.

  sudo /usr/bin/python3 pineapple_wake.py install WAKE_KEY --every 30 --start 15 --end 21
  sudo /usr/bin/python3 pineapple_wake.py uninstall

During the chosen hours the Mac wakes on a timer, looks for a signed wake
request on ntfy.sh, and goes back to sleep if there is none.
"""
import argparse, datetime, hashlib, hmac, json, os, plistlib, re, shutil, subprocess, sys, time

FOLDER = "/Library/PineappleLink"
SCRIPT, CONFIG = FOLDER + "/pineapple_wake.py", FOLDER + "/config.json"
LABEL = "com.pineapplelink.wake"
PLIST = "/Library/LaunchDaemons/%s.plist" % LABEL
PMSET = "/usr/bin/pmset"


def topic(key):
    return "pl-" + hashlib.sha256(("pl-topic|" + key).encode()).hexdigest()[:32]


def signature(key, stamp):
    return hmac.new(key.encode(), ("wake|%s" % stamp).encode(), hashlib.sha256).hexdigest()


def newest_request(key, text, now, max_age, handled):
    best = 0
    for line in text.splitlines():
        try:
            stamp, sig = json.loads(line).get("message", "").split(".")
            value = int(stamp)
        except (ValueError, AttributeError):
            continue
        fresh = handled < value and now - max_age <= value <= now + 300
        if fresh and hmac.compare_digest(sig.encode(), signature(key, stamp).encode()):
            best = max(best, value)
    return best


def next_slot(now, every, start, end):
    t = datetime.datetime.fromtimestamp(now).replace(second=0, microsecond=0)
    for _ in range(2 * 24 * 60):
        t += datetime.timedelta(minutes=1)
        minutes = t.hour * 60 + t.minute
        if start * 60 <= minutes <= end * 60 and (minutes - start * 60) % every == 0:
            return t
    raise ValueError("no slot")


def idle_seconds():
    out = subprocess.run(["/usr/sbin/ioreg", "-c", "IOHIDSystem", "-d", "4"], capture_output=True, text=True).stdout
    m = re.search(r'"HIDIdleTime" = (\d+)', out)
    return int(m.group(1)) / 1e9 if m else 0


def fetch(key, minutes):
    url = "https://ntfy.sh/%s/json?poll=1&since=%dm" % (topic(key), minutes)
    for _ in range(6):
        r = subprocess.run(["/usr/bin/curl", "-fsS", "-m", "10", "--max-filesize", "200000", url], capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout
        time.sleep(5)
    return ""


def run():
    with open(CONFIG) as f:
        c = json.load(f)
    key, every = c["key"], c["every"]
    age, handled, planned, last = every * 60 + 600, 0, None, time.time()
    due = 0
    while True:
        now = time.time()
        slept = now - last > 60
        by_timer = slept and planned is not None and -30 <= now - planned.timestamp() <= 120
        if slept or now >= due:
            found = newest_request(key, fetch(key, age // 60), time.time(), age, handled)
            if found:
                handled = found
                print("Wake request accepted.", flush=True)
                subprocess.run(["/usr/bin/caffeinate", "-u", "-t", "5"])
                subprocess.Popen(["/usr/bin/caffeinate", "-di", "-t", str(c["awake"] * 60)])
            elif by_timer:
                time.sleep(60)
                if idle_seconds() > 55:
                    last = time.time()
                    planned = plan(c, planned)
                    due = planned.timestamp()
                    subprocess.run([PMSET, "sleepnow"])
                    time.sleep(10)
                    continue
        if planned is None or time.time() >= planned.timestamp():
            planned = plan(c, planned)
            due = planned.timestamp()
        last = time.time()
        time.sleep(10)


def plan(c, old):
    slot = next_slot(time.time(), c["every"], c["start"], c["end"])
    if slot != old:
        stamp = slot.strftime("%m/%d/%y %H:%M:%S")
        subprocess.run([PMSET, "schedule", "wake", stamp])
        with open(FOLDER + "/planned", "w") as f:
            f.write(stamp)
    return slot


def install(a):
    if not re.fullmatch("[0-9a-f]{64}", a.key):
        sys.exit("That is not a wake key. Copy it from the host page.")
    if not (5 <= a.every <= 240 and 0 <= a.start < a.end <= 23):
        sys.exit("Use --every 5 to 240, and --start earlier than --end (0 to 23).")
    uninstall(quiet=True)
    os.makedirs(FOLDER, mode=0o755, exist_ok=True)
    shutil.copyfile(os.path.abspath(__file__), SCRIPT)
    fd = os.open(CONFIG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"key": a.key, "every": a.every, "start": a.start, "end": a.end, "awake": a.awake}, f)
    with open(PLIST, "wb") as f:
        plistlib.dump({"Label": LABEL, "ProgramArguments": ["/usr/bin/python3", "-I", SCRIPT, "run"], "RunAtLoad": True,
                       "KeepAlive": True, "StandardOutPath": "/var/log/pineapplelink.log",
                       "StandardErrorPath": "/var/log/pineapplelink.log"}, f)
    for path, mode in ((FOLDER, 0o755), (SCRIPT, 0o644), (PLIST, 0o644)):
        os.chown(path, 0, 0)
        os.chmod(path, mode)
    subprocess.run(["/bin/launchctl", "bootstrap", "system", PLIST], check=True)
    print("Installed. This Mac checks in every %d minutes from %d:00 to %d:00." % (a.every, a.start, a.end))


def uninstall(quiet=False):
    if os.path.exists(PLIST):
        subprocess.run(["/bin/launchctl", "bootout", "system/" + LABEL], capture_output=True)
        os.remove(PLIST)
    try:
        with open(FOLDER + "/planned") as f:
            subprocess.run([PMSET, "schedule", "cancel", "wake", f.read()], capture_output=True)
    except OSError:
        pass
    shutil.rmtree(FOLDER, ignore_errors=True)
    if not quiet:
        print("Removed.")


def main():
    p = argparse.ArgumentParser(description="Pineapple Link check-in service")
    s = p.add_subparsers(dest="cmd", required=True)
    i = s.add_parser("install")
    i.add_argument("key")
    i.add_argument("--every", type=int, default=30, help="minutes between check-ins")
    i.add_argument("--start", type=int, default=15, help="first hour, 0 to 23")
    i.add_argument("--end", type=int, default=21, help="last hour, 0 to 23")
    i.add_argument("--awake", type=int, default=20, help="minutes to stay awake after a request")
    s.add_parser("uninstall")
    s.add_parser("run")
    a = p.parse_args()
    if sys.platform != "darwin" or os.geteuid() != 0:
        sys.exit("Run this on the host Mac from an admin account, with sudo.")
    {"install": lambda: install(a), "uninstall": uninstall, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
