#!/usr/bin/python3
"""Claude Code hook for the session board.

Run by Claude Code at each hook event (see the project's settings.local.json).
It records one small JSON file per chat in ~/.claude/session-board/state/ and
exits at once. It never prints and always exits 0, so it can't block a chat.
"""

import hashlib
import json
import os
import sys
import time

STATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'state')
MAX_AGENTS = 30
MAX_CALLS = 60
# Calls made together start within this long of each other.
TOGETHER_MS = 2000


def first_line(text, limit=140):
    for line in (text or '').splitlines():
        line = line.strip()
        if line:
            return line[:limit]
    return ''


def asking(tool, args):
    """What the person is being asked: the question, or what would run."""
    args = args if isinstance(args, dict) else {}
    questions = args.get('questions')
    if isinstance(questions, list) and questions and isinstance(questions[0], dict):
        more = len(questions) - 1
        return first_line(questions[0].get('question'), 200) + (' (+%d more)' % more if more else '')
    said = next((args[k] for k in ('description', 'command', 'file_path', 'url', 'query')
                 if isinstance(args.get(k), str) and args[k].strip()), '')
    return first_line(tool + (': ' + said.strip() if said else ''), 200)


def apply(s, e, now):
    ev = e.get('hook_event_name')
    src = e.get('agent_id') or 'main'
    tool = e.get('tool_name') or ''
    agents = s.setdefault('agents', {})
    # Several agents can wait at once, so each wait is kept until its own call is answered.
    waits = s.setdefault('waits', [])
    calls = s.setdefault('calls', {})       # tool_use_id -> who made the call, and which
    call_id = e.get('tool_use_id')
    # A hash, so what tools were given isn't copied to disk.
    which = [src, tool, hashlib.sha256(json.dumps(e.get('tool_input'), sort_keys=True).encode()).hexdigest()[:16]]

    def status(value, why=None):
        s['status'] = value
        s['since'] = now
        s['why'] = why

    def wait(why, call, ask):
        if not any(w['call'] == call for w in waits):
            waits.append({'agent': src, 'call': call, 'why': why, 'ask': ask, 'at': now})
        show()

    def answered(done):
        waits[:] = [w for w in waits if not done(w)]
        show()

    def show():
        if waits:
            s.update(status='waiting', since=waits[0]['at'], why=waits[0]['why'], ask=waits[0]['ask'])
        elif s.get('status') == 'waiting':
            status('working')
            s['ask'] = ''

    def over(value, why=None, everyone=True):
        """The turn ended or a new one began. Agents in the background can still be waiting."""
        waits[:] = [] if everyone else [w for w in waits if w['agent'] != 'main']
        for key in [k for k, c in calls.items() if everyone or c[0] == 'main']:
            del calls[key]
        s['ask'] = ''
        status(value, why)
        show()

    if ev == 'SessionStart':
        if s.get('status') in (None, 'ended'):
            status('idle')
    elif ev == 'UserPromptSubmit':
        if e.get('session_title'):
            s['title'] = e['session_title']
        if not s.get('firstPrompt'):
            s['firstPrompt'] = first_line(e.get('prompt'))
        over('working', everyone=False)
    elif ev == 'PreToolUse':
        # Declining a request has no event of its own. The agent moving on to another call shows it.
        answered(lambda w: w['agent'] == src and now - w['at'] > TOGETHER_MS or w['call'] == 'notice')
        if call_id:
            calls[call_id] = which
            for key in list(calls)[:-MAX_CALLS]:
                del calls[key]
        if tool == 'AskUserQuestion':
            wait('question', call_id or which, asking(tool, e.get('tool_input')))
        else:
            if tool in ('Agent', 'Task') and src == 'main':
                desc = (e.get('tool_input') or {}).get('description') or ''
                s.setdefault('pendingAgentDescriptions', []).append(desc[:120])
    elif ev in ('PostToolUse', 'PostToolUseFailure', 'PermissionDenied'):
        answered(lambda w: w['call'] in (call_id or which, which, 'notice'))
        calls.pop(call_id, None)
    elif ev == 'PermissionRequest':
        # It has no tool_use_id, so find the call it is about. A question is already waiting by now.
        if tool != 'AskUserQuestion':
            taken = [w['call'] for w in waits]
            call = next((i for i, c in calls.items() if c == which and i not in taken), which)
            wait('approval', call, asking(tool, e.get('tool_input')))
    elif ev == 'Notification':
        # It doesn't say what it is about, so it counts only when nothing else explains the wait.
        if e.get('notification_type') == 'permission_prompt' and not waits:
            wait('approval', 'notice', '')
    elif ev == 'Stop':
        over('finished', everyone=False)
    elif ev == 'StopFailure':
        over('failed', first_line(e.get('error_details') or e.get('last_assistant_message') or str(e.get('error') or '')))
    elif ev == 'Interrupt':
        over('finished', 'stopped')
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
        answered(lambda w: w['agent'] == src)
    elif ev == 'SessionEnd':
        for a in agents.values():
            if a.get('status') == 'working':
                a.update(status='done', endedAt=now)
        over('ended', str(e.get('reason') or ''))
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


if __name__ == '__main__':
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
