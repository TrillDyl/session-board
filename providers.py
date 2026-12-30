"""Read local Codex metadata and bounded tails of user-facing transcripts."""
import json
import os
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import transcripts
from platform_support import project_name

HOME = Path(os.environ.get('CODEX_HOME', '~/.codex')).expanduser()
SOURCES = {}


def tail(path, size):
    with open(path, 'rb') as f:
        f.seek(max(0, os.fstat(f.fileno()).st_size - size))
        for line in f:
            if not line.startswith(b'{'):
                continue
            try:
                yield json.loads(line)
            except (ValueError, UnicodeError):
                continue


@lru_cache(maxsize=1024)
def recent(path, modified, size, provider):
    status, started, last = None, None, 0
    reply, events = '', []
    for row in tail(path, size):
        at = transcripts.ms(row.get('timestamp') or '')
        kind = row.get('type')
        if provider == 'Claude':
            if kind == 'assistant':
                text = transcripts.text_of((row.get('message') or {}).get('content'))
                if text.strip():
                    reply = text[:16000]
                    events.append((at, 'Assistant replied'))
            elif kind == 'user' and not row.get('isMeta') and isinstance((row.get('message') or {}).get('content'), str):
                events.append((at, 'Message sent'))
            continue
        payload = row.get('payload')
        if not isinstance(payload, dict):
            continue
        last = max(last, at)
        event = payload.get('type')
        if kind == 'event_msg':
            if event == 'task_started':
                status, started = 'working', at
                events.append((at, 'Turn started'))
            elif event in ('task_complete', 'turn_aborted', 'task_failed'):
                status = 'failed' if event == 'task_failed' else 'done'
                events.append((at, {'task_complete':'Turn completed','turn_aborted':'Turn stopped','task_failed':'Turn failed'}[event]))
                if payload.get('last_agent_message'):
                    reply = payload['last_agent_message'][:16000]
            elif event == 'agent_message' and payload.get('message'):
                reply = payload['message'][:16000]
        elif kind == 'response_item' and event == 'message' and payload.get('role') == 'assistant':
            text = '\n'.join(x.get('text','') for x in payload.get('content',[]) if x.get('type') == 'output_text')
            if text.strip():
                reply = text[:16000]
    return status, started, last, reply, events[-16:]


def read(path, provider, size=262144):
    try:
        return recent(path, os.stat(path).st_mtime_ns, size, provider)
    except (OSError, ValueError, TypeError, AttributeError):
        return None, None, 0, '', []


def preview(sid):
    provider, path = SOURCES.get(sid, ('Claude', None))
    if not path:
        return {'reply':'','events':[]}
    _, _, _, reply, events = read(path, provider, 2097152)
    return {'reply':reply, 'events':events}


def threads(path):
    def query(options):
        with closing(sqlite3.connect(path.as_uri()+options, uri=True, timeout=.2)) as db:
            return db.execute("""SELECT id,cwd,title,created_at,updated_at,rollout_path
                FROM threads WHERE archived=0 AND source NOT LIKE '%subagent%'
                ORDER BY updated_at DESC""").fetchall()
    try:
        return query('?mode=ro')
    except sqlite3.OperationalError:
        # A WAL database whose -wal/-shm files are gone cannot be opened read-only.
        # With no pending WAL the main file is complete, so read it as immutable.
        wal = Path(str(path)+'-wal')
        if wal.exists() and wal.stat().st_size:
            raise
        return query('?mode=ro&immutable=1')


def codex(now):
    databases = sorted(HOME.glob('state_[0-9]*.sqlite'), key=lambda p:int(p.stem.split('_')[-1]), reverse=True)
    if not databases:
        return [], [], None
    chats, records = [], []
    try:
        rows = threads(databases[0].resolve())
    except (sqlite3.Error, OSError):
        return [], [], 'Codex index unavailable'
    for uid, cwd, title, created, updated, path in rows:
        if not cwd:
            continue
        sid = 'codex-' + uid
        status, started, last = None, None, 0
        if path and Path(path).resolve().is_relative_to((HOME/'sessions').resolve()):
            SOURCES[sid] = ('Codex',path)
            try:
                modified = os.stat(path).st_mtime * 1000
            except OSError:
                modified = 0
            if max(updated*1000, modified) > now-86400000:
                status, started, last, _, _ = read(path, 'Codex')
                if not status and last > now-900000:
                    status, started, last, _, _ = read(path, 'Codex', 2097152)
        edge = max(last, updated*1000)
        if status == 'working' and now-edge > 1800000:
            status = 'done'
        status = status or 'done'
        active = started if status == 'working' else None
        records.append(dict(cwd=cwd,lastActivityAt=edge,lastFocusedAt=edge,turnOpenAt=active))
        chats.append(dict(id=sid,provider='Codex',cwd=cwd,project=project_name(cwd) or cwd,
                          title=transcripts.clip(title,150) or 'Codex session',status=status,
                          startedAt=created*1000,lastActivityAt=edge,turnStartedAt=active,
                          link='codex://threads/'+uid))
    return chats, records, None
