"""Live plan limits for the account Claude Code is signed in to.

Runs `claude -p /usage`, a local command that uses no tokens, in the background
while a page is open. Without a reading the board keeps the app's saved samples.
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

EVERY = 120         # seconds between readings
# The board has no console on Windows, so each reading would flash one up.
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
SLOWEST = 1800      # the most a run of failures stretches that to
HERE = os.path.dirname(os.path.abspath(__file__))
LINE = re.compile(r'^Current (?:session|week \(([^)]+)\)): (\d+(?:\.\d+)?)% used(?: · resets (.+?) \(([^)]+)\))?\s*$', re.M)
WHEN = re.compile(r'^(?:([A-Z][a-z]{2}) (\d{1,2})(?:, (\d{4}))? at )?(\d{1,2})(?::(\d{2}))?(am|pm)$')

LATEST = {}                     # organisation id -> {at, windows}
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


def run(*args):
    exe = shutil.which('claude') or os.path.expanduser('~/.local/bin/claude' + ('.exe' if os.name == 'nt' else ''))
    done = subprocess.run([exe, *args], cwd=HERE, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=45, check=True,
                          creationflags=NO_WINDOW)
    return json.loads(done.stdout)


def refresh():
    org = run('auth', 'status').get('orgId')
    if not org:
        raise ValueError('not signed in')
    said = run('-p', '/usage', '--safe-mode', '--no-session-persistence', '--output-format', 'json')
    if said.get('local_command') != 'usage' or said.get('num_turns'):
        raise Unsupported
    now = int(time.time()*1000)
    windows = parse(said.get('result') or '', now)
    if not windows:
        raise ValueError('no limits in the answer')
    LATEST[org] = dict(at=now, windows=windows, live=True)


def watch():
    pause = EVERY
    while True:
        WANTED.wait()
        WANTED.clear()
        try:
            refresh()
            pause = EVERY
        except Unsupported:
            return      # asking again could cost tokens
        except Exception:
            pause = min(pause*2, SLOWEST)
        time.sleep(pause)
