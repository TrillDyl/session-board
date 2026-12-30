#!/usr/bin/python3
"""Claude Code hook for the session board.

Run by Claude Code at each hook event (see the project's settings.local.json).
It records one small JSON file per chat in ~/.claude/session-board/state/ and
exits at once. It never prints and always exits 0, so it can't block a chat.
"""

import json
import os
import sys
import time

STATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'state')
MAX_AGENTS = 30


def first_line(text, limit=140):
    for line in (text or '').splitlines():
        line = line.strip()
        if line:
            return line[:limit]
    return ''


def apply(s, e, now):
    ev = e.get('hook_event_name')
    src = e.get('agent_id') or 'main'
    tool = e.get('tool_name') or ''
    agents = s.setdefault('agents', {})

    def status(value, why=None):
        s['status'] = value
        s['since'] = now
        s['why'] = why

    def wait(why):
        if s.get('status') != 'waiting':
            status('waiting', why)
        s['waitingFor'] = src

    def unwait():
        if s.get('status') == 'waiting' and s.get('waitingFor') == src:
            status('working')
            s['waitingFor'] = None

    if ev == 'SessionStart':
        s.setdefault('status', 'idle')
    elif ev == 'UserPromptSubmit':
        if e.get('session_title'):
            s['title'] = e['session_title']
        if not s.get('firstPrompt'):
            s['firstPrompt'] = first_line(e.get('prompt'))
        status('working')
        s['waitingFor'] = None
    elif ev == 'PreToolUse':
        if tool == 'AskUserQuestion':
            wait('question')
        else:
            unwait()
            if tool in ('Agent', 'Task') and src == 'main':
                desc = (e.get('tool_input') or {}).get('description') or ''
                s.setdefault('pendingAgentDescriptions', []).append(desc[:120])
    elif ev in ('PostToolUse', 'PostToolUseFailure', 'PermissionDenied'):
        unwait()
    elif ev == 'PermissionRequest':
        wait('approval')
    elif ev == 'Notification':
        if e.get('notification_type') == 'permission_prompt':
            wait('approval')
    elif ev == 'Stop':
        status('finished')
        s['waitingFor'] = None
    elif ev == 'StopFailure':
        status('failed', first_line(e.get('error_details') or str(e.get('error') or '')))
        s['waitingFor'] = None
    elif ev == 'Interrupt':
        status('finished', 'stopped')
        s['waitingFor'] = None
    elif ev == 'SubagentStart':
        pending = s.get('pendingAgentDescriptions') or []
        desc = pending.pop(0) if pending else ''
        s['pendingAgentDescriptions'] = pending
        agents[e.get('agent_id') or str(now)] = {
            'type': e.get('agent_type') or 'subagent',
            'title': desc,
            'status': 'working',
            'startedAt': now,
            'endedAt': None,
            'summary': '',
        }
    elif ev == 'SubagentStop':
        a = agents.get(e.get('agent_id') or '')
        if a is not None:
            a['status'] = 'done'
            a['endedAt'] = now
            a['summary'] = first_line(e.get('last_assistant_message'))
        if s.get('waitingFor') == e.get('agent_id'):
            unwait()
    elif ev == 'SessionEnd':
        status('ended', str(e.get('reason') or ''))
        s['endedAt'] = now

    if len(agents) > MAX_AGENTS:
        for key in sorted(agents, key=lambda k: agents[k].get('startedAt') or 0)[:-MAX_AGENTS]:
            del agents[key]


def main():
    try:
        e = json.loads(sys.stdin.buffer.read())
    except Exception:
        return
    sid = e.get('session_id')
    if not sid or not e.get('hook_event_name'):
        return
    os.makedirs(STATE_DIR, exist_ok=True)
    now = int(time.time() * 1000)
    path = os.path.join(STATE_DIR, os.path.basename(sid) + '.json')
    with open(path, 'a+', encoding='utf-8') as f:
        if os.name == 'nt':
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        raw = f.read()
        try:
            s = json.loads(raw) if raw.strip() else {}
        except Exception:
            s = {}
        s.setdefault('sessionId', sid)
        s.setdefault('startedAt', now)
        s['cwd'] = s.get('cwd') or e.get('cwd') or ''
        s['updatedAt'] = now
        apply(s, e, now)
        f.seek(0)
        f.truncate()
        json.dump(s, f)


try:
    main()
except Exception:
    pass
sys.exit(0)
