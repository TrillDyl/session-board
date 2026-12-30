"""Live plan limits for every account with a Claude Code sign-in on this computer.

Runs `claude -p /usage`, a local command that uses no tokens, in the background
while a page is open. It reports one account, so another app profile gets its own
sign-in: a folder in logins/ named after the profile, used as CLAUDE_CONFIG_DIR.
Without a reading the board keeps the app's saved samples.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from platform_support import with_env

EVERY = 120         # seconds between readings
SLOWEST = 1800      # the most a run of failures stretches that to
SIGNED_OUT = 20     # seconds between looks at a login nobody has finished
# The board has no console on Windows, so each reading would flash one up.
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
HERE = os.path.dirname(os.path.abspath(__file__))
LOGINS = os.path.join(HERE, 'logins')
PLACES = (['~/.local/bin', '~/AppData/Roaming/npm'] if os.name == 'nt' else
          ['~/.local/bin', '~/.claude/local', '/opt/homebrew/bin', '/usr/local/bin'])
MAIN = ''           # the sign-in Claude Code itself uses
LINE = re.compile(r'^Current (?:session|week \(([^)]+)\)): (\d+(?:\.\d+)?)% used(?: · resets (.+?) \(([^)]+)\))?\s*$', re.M)
WHEN = re.compile(r'^(?:([A-Z][a-z]{2}) (\d{1,2})(?:, (\d{4}))? at )?(\d{1,2})(?::(\d{2}))?(am|pm)$')

LATEST = {}                     # organisation id -> {at, windows}
SIGNED_IN = {}                  # login -> its organisation id, or '' when signed out
WANTED = threading.Event()      # a page has asked since the last reading


class Unsupported(Exception):
    """This Claude Code did not treat /usage as a local command."""


def reset_ms(text, zone, now):
    """'Dec 30 at 6pm' or 'Jan 5, 2027 at 8pm' as ms, or 0 if it reads differently."""
    m = WHEN.match(text or '')
    if not m:
        return 0
    month, day, year, hour, minute, half = m.groups()
    try:
        try:
            tz = ZoneInfo(zone)
        except ZoneInfoNotFoundError:
            tz = None       # Windows has no zone database. Claude Code prints this computer's zone.
        today = datetime.fromtimestamp(now/1000, tz)
        clock = datetime.strptime('%s:%s%s' % (hour, minute or '00', half), '%I:%M%p')
        date = today
        if month:
            date = datetime.strptime('%s %s %s' % (month, day, year or today.year), '%b %d %Y')
        at = datetime(date.year, date.month, date.day, clock.hour, clock.minute, tzinfo=today.tzinfo)
        if not month and at < today:
            at += timedelta(days=1)
        elif month and not year and at < today - timedelta(days=180):
            at = at.replace(year=at.year+1)
        return int(at.timestamp()*1000)
    except (ValueError, KeyError, OSError):
        return 0


def parse(text, now):
    windows = {}
    for scope, used, when, zone in LINE.findall(text):
        label = '5 hours' if not scope else 'Weekly' if scope == 'all models' else 'Weekly · ' + scope
        windows[label] = {'used': float(used) if '.' in used else int(used)}
        reset = reset_ms(when, zone, now)
        if reset:
            windows[label]['reset'] = reset
    return windows


def logins():
    try:
        return [MAIN] + sorted(e.name for e in os.scandir(LOGINS) if e.is_dir())
    except OSError:
        return [MAIN]


def sign_in_command(login, email=''):
    return with_env('CLAUDE_CONFIG_DIR', os.path.join(LOGINS, login),
                    ['claude', 'auth', 'login'] + (['--email', email] if email else []))


def search_path():
    """PATH plus the usual install folders, which a service started at login does not get."""
    return os.pathsep.join([os.environ.get('PATH') or os.defpath] + [os.path.expanduser(p) for p in PLACES])


def executable():
    """Where Claude Code is installed, or None."""
    return shutil.which('claude', path=search_path())


def run(login, *args, check=True):
    exe = executable()
    if not exe:
        raise FileNotFoundError('Claude Code is not installed')
    env = dict(os.environ, PATH=search_path())      # an npm install also has to find node
    if login:
        env['CLAUDE_CONFIG_DIR'] = os.path.join(LOGINS, login)
    done = subprocess.run([exe, *args], cwd=HERE, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=45, check=check,
                          creationflags=NO_WINDOW)
    return json.loads(done.stdout)


def refresh(login=MAIN):
    """Take one reading. Returns the seconds to wait before the next."""
    status = run(login, 'auth', 'status', check=False)      # exits 1 when signed out, with a full answer
    org = SIGNED_IN[login] = status.get('loggedIn') and status.get('orgId') or ''
    if not org:
        return SIGNED_OUT
    said = run(login, '-p', '/usage', '--safe-mode', '--no-session-persistence', '--output-format', 'json')
    if said.get('local_command') != 'usage' or said.get('num_turns'):
        raise Unsupported
    now = int(time.time()*1000)
    windows = parse(said.get('result') or '', now)
    if not windows:
        raise ValueError('no limits in the answer')
    LATEST[org] = dict(at=now, windows=windows, live=True)
    return EVERY


def watch():
    os.makedirs(LOGINS, mode=0o700, exist_ok=True)
    due, pause = {}, {}
    while True:
        WANTED.wait()
        WANTED.clear()
        for login in logins():
            if time.monotonic() < due.get(login, 0):
                continue
            try:
                pause[login] = refresh(login)
            except Unsupported:
                return      # asking again could cost tokens
            except Exception:
                pause[login] = min(max(pause.get(login, 0), EVERY)*2, SLOWEST)
            due[login] = time.monotonic() + pause[login]
        time.sleep(5)
