#!/usr/bin/python3
"""Serves the session board on this computer only (127.0.0.1).

GET /             the board page (index.html beside this file)
GET /status.json  the project's chats and their agents, built on each request
                  from the Claude app's session records, the transcripts
                  (transcripts.py) and what hook.py recorded.
GET /agent.json?id=  one agent in full: its prompt, steps and output.

All three take ?project=: a folder path, a project's name (or part of it), or
"all". Without it they show --root, so one server covers every project.

Started at login by ~/Library/LaunchAgents/local.session-board.plist on macOS
and by windows_service.py, from a Startup shortcut, on Windows.
Usage: server.py --root <project folder> [--port 47615]
"""
import argparse
import ntpath
from platform_support import hold, in_project, project_name, project_path
import glob
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import transcripts
import providers
import metrics
import routing
import usage
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(HERE, 'state')
# A chat with no app record (a terminal chat) is shown this long after its last event,
# or for as long as it stays open.
TERMINAL_CHAT_TTL_MS = 12 * 3600 * 1000
# The page gets this many finished agents per chat, newest first.
MAX_FINISHED = 60
# An agent reported by hand (hook.py) is one the transcripts already show if one of
# those was started, or sent more work, this close to it.
SAME_AGENT_MS = 90 * 1000
# A background agent with nothing new for this long no longer keeps an unread chat in Working.
QUIET_AGENT_MS = 30 * 60 * 1000

ARGS = None
LOCK = threading.Lock()
DETAIL = {}     # agent id -> its full record, from the last build that saw it
BOARDS = {}     # ?project= -> (when built, the response), shared by every open page
SHARE_S = 2.5   # just under the page's fastest refresh


def load_json(path):
    try:
        with open(path, encoding='utf-8-sig') as f:
            return json.load(f)
    except Exception:
        return None


def hook_agents(hook, known, alive):
    """Agents only hook.py knows about: those whose transcript is missing or that have none."""
    out = []
    ids = {a['id'] for a in known}
    begun = [t for a in known for t in [a['startedAt']] + [m['at'] for m in a['messages']]]
    for aid, a in sorted((hook or {}).get('agents', {}).items(), key=lambda kv: kv[1].get('startedAt') or 0):
        if aid in ids:
            continue
        start = a.get('startedAt') or 0
        if any(abs(t - start) <= SAME_AGENT_MS for t in begun):
            continue
        out.append({
            'id': aid, 'title': a.get('title') or a.get('type') or 'Subagent', 'type': a.get('type') or '',
            'model': '', 'status': 'done' if a.get('status') != 'working' else 'working' if alive else 'stopped',
            'startedAt': start, 'endedAt': a.get('endedAt'), 'lastActivityAt': a.get('endedAt') or start,
            'toolCalls': None, 'current': '', 'lastStep': '', 'note': '', 'startedBy': None,
            'messages': [], 'steps': [], 'output': a.get('summary') or '',
        })
    return out


def add_agents(agents, found, owner_id, owner_title, link):
    for a in found:
        agents.append(dict(a, ownerId=owner_id, ownerTitle=owner_title, ownerLink=link))


def for_list(a):
    """What the list shows. The full text goes out only when a card is opened."""
    out = {k: v for k, v in a.items() if k not in ('messages', 'steps', 'output', 'toolUseId')}
    out['prompt'] = transcripts.clip(a['messages'][0]['text'], 200) if a['messages'] else ''
    out['followUps'] = max(0, len(a['messages']) - 1)
    out['stepCount'] = len(a['steps'])
    out['outputPreview'] = transcripts.clip(a['output'], 240)
    return out


records = metrics.records


def turn_began(r, live):
    """When the turn an app chat is in began, or None between turns.

    The app used to write turnOpenAt. Versions since late 2026 don't, so go by
    what Claude Code says about the running session.
    """
    if r.get('turnOpenAt'):
        return r['turnOpenAt']
    says = next((live[i] for i in app_ids(r) if i in live), {})
    if says.get('status') in ('busy', 'waiting'):
        return says.get('statusUpdatedAt') or says.get('updatedAt') or r.get('lastTurnEdgeAt') or 1
    return None


def blocked_on(r):
    """What Claude's own summary of its last reply says it needs from the person, or ''."""
    said = r.get('postTurnSummary')
    if not isinstance(said, dict) or said.get('status_category') != 'blocked':
        return ''
    if not said.get('summarizes_uuid') or said['summarizes_uuid'] != r.get('lastAssistantUuid'):
        return ''       # about an earlier reply
    return transcripts.clip(said.get('needs_action'), 240)


def projects(recs, live):
    """Every folder that has had a chat, most recently used first."""
    found = {}
    for r in recs:
        p = found.setdefault(project_path(r['cwd']), {'path': r['cwd'], 'name': project_name(r['cwd']),
                                        'chats': 0, 'working': 0, 'unread': 0, 'lastActivityAt': 0})
        edge = r.get('lastTurnEdgeAt') or r.get('lastActivityAt') or 0
        p['lastActivityAt'] = max(p['lastActivityAt'], edge)
        if r.get('isArchived'):
            continue
        p['chats'] += 1
        if turn_began(r, live):
            p['working'] += 1
        elif (r.get('lastFocusedAt') or 0) < edge:
            p['unread'] += 1
    return sorted(found.values(), key=lambda p: -p['lastActivityAt'])


def find_root(wanted):
    """The folder ?project= means, or None if no project matches."""
    wanted = (wanted or '').strip()
    if not wanted:
        return ARGS.root
    if wanted.lower() == 'all':
        return '/'
    if ntpath.splitdrive(wanted)[0] and ntpath.isabs(wanted):
        return ntpath.normpath(wanted)
    if wanted.startswith('/'):
        return wanted.rstrip('/') or '/'
    key = re.sub(r'[^a-z0-9]', '', wanted.lower())
    known = [(re.sub(r'[^a-z0-9]', '', p['name'].lower()), p['path']) for p in all_projects()]
    return (next((path for name, path in known if name == key), None)
            or next((path for name, path in known if key and key in name), None))


def hook_states():
    hooks = {}
    for p in glob.glob(os.path.join(STATE_DIR, '*.json')):
        h = load_json(p)
        if h and h.get('sessionId'):
            hooks[h['sessionId']] = h
    return hooks


def app_ids(r):
    """The transcripts a Claude app record stands for."""
    return list(dict.fromkeys(i for i in (r.get('cliSessionId'), r.get('lastAssistantCliSessionId')) if i))


def terminal_chats(recs, hooks, live, now):
    """Chats with a transcript and no app record. (chat, path) for each."""
    out = []
    skip = {i for r in recs for i in app_ids(r)}
    for sid, path in transcripts.recent_chats(now - TERMINAL_CHAT_TTL_MS, live).items():
        if sid in skip or not transcripts.by_hand(path):
            continue
        chat = transcripts.tail(transcripts.ChatFile, path)
        if not chat.first_prompt or not chat.cwd:
            continue        # opened, or cleared, and nothing asked yet
        status, why, waiting_since, turn, detail = 'done', None, None, None, ''
        hook = hooks.get(sid) or {}
        if sid in live:
            # Newer versions say what they are doing. For others go by the last turn.
            says = live[sid].get('status')
            if says == 'busy' or chat.turn_open and says in (None, 'waiting'):
                status, turn = 'working', chat.turn_open or live[sid].get('statusUpdatedAt')
                asked, question = max(chat.questions.values(), default=(0, ''))
                if hook.get('status') == 'waiting' and (hook.get('since') or 0) >= (turn or 0) - 2000:
                    status, waiting_since = 'waiting', hook.get('since')
                    why, detail = hook.get('why'), hook.get('ask') or question
                elif says == 'waiting' or asked:
                    status, why, detail = 'waiting', 'question' if asked else None, question
                    waiting_since = asked or live[sid].get('statusUpdatedAt')
        if status == 'done' and hook.get('status') == 'failed' and (hook.get('since') or 0) >= chat.last - 5000:
            status, detail = 'failed', hook.get('why') or ''
        out.append(({
            'id': sid, 'title': (chat.title or chat.auto_title or chat.first_prompt) + ' (terminal)',
            'cwd': chat.cwd, 'project': project_name(chat.cwd), 'status': status, 'why': why, 'detail': detail,
            'startedAt': chat.started, 'turnStartedAt': turn if status == 'working' else None,
            'waitingSince': waiting_since, 'lastActivityAt': chat.last, 'link': None, 'parentId': None,
        }, path))
    return out


def terminal_folders(terminal):
    """These chats as records for projects(). The board can't tell if one was read, so none count as unread."""
    return [dict(cwd=c['cwd'], lastActivityAt=c['lastActivityAt'], lastFocusedAt=c['lastActivityAt'],
                 turnOpenAt=c['turnStartedAt']) for c, _ in terminal]


def all_projects():
    now, recs = int(time.time() * 1000), records()
    live = transcripts.live_sessions()
    terminal = terminal_chats(recs, hook_states(), live, now)
    return projects(recs + providers.codex(now)[1] + terminal_folders(terminal), live)


def build(root):
    now = int(time.time() * 1000)
    hooks = hook_states()
    live = transcripts.live_sessions()
    chats, agents, used = [], [], set()
    recs = records()
    for r in recs:
        cli_ids = app_ids(r)
        used.update(cli_ids)
        if not in_project(r['cwd'], root):
            continue
        if r.get('isArchived'):
            continue
        hook = next((hooks[i] for i in cli_ids if i in hooks), None)
        found, asked, question, prompted = [], 0, '', 0
        source = None
        for i in cli_ids:
            path = transcripts.chat_path(i)
            if path:
                source = source or path
                chat, theirs = transcripts.agents_in(path, i in live)
                found += theirs
                asked, question = max([(asked, question)] + list(chat.questions.values()))
                prompted = max(prompted, chat.turn_open)
        found += hook_agents(hook, found, any(i in live for i in cli_ids))

        turn_open = turn_began(r, live)
        if turn_open and not r.get('turnOpenAt'):
            turn_open = prompted or turn_open       # the session's own time moves on during a turn
        waiting = any(live[i].get('status') == 'waiting' for i in cli_ids if i in live)
        edge = r.get('lastTurnEdgeAt') or r.get('lastActivityAt') or 0
        waiting_since, why, detail, seen = None, None, '', (r.get('lastFocusedAt') or 0) >= edge
        if turn_open:
            status = 'working'
            if hook and hook.get('status') == 'waiting' and (hook.get('since') or 0) >= turn_open - 2000:
                status, waiting_since, why = 'waiting', hook.get('since'), hook.get('why')
                detail = hook.get('ask') or question
            elif asked >= turn_open - 2000:
                status, waiting_since, why, detail = 'waiting', asked, 'question', question
            elif waiting:
                status = 'waiting'
                waiting_since = max(live[i].get('statusUpdatedAt') or 0 for i in cli_ids if i in live) or None
        elif r.get('error') and (r.get('errorAt') or 0) >= edge - 5000:
            status, detail = 'failed', transcripts.clip(r['error'], 240)
        elif hook and hook.get('status') == 'failed' and (hook.get('since') or 0) >= edge - 5000:
            status, detail = 'failed', hook.get('why') or ''
        elif blocked_on(r):
            status, detail = 'blocked', blocked_on(r)
        else:
            status = 'done' if seen else 'unread'
        # The turn is over, but agents it left in the background are still going. One that
        # has gone quiet may be stuck, and must not hide a reply nobody has read.
        if status in ('done', 'unread') and any(
                a['status'] == 'working' and (seen or now - a['lastActivityAt'] < QUIET_AGENT_MS) for a in found):
            status = 'working'
        if status == 'working' and not prompted and any(a['status'] == 'working' for a in found):
            why = 'agents'

        sid = r.get('sessionId')
        providers.SOURCES[sid] = ('Claude',source)
        title = r.get('title') or (hook or {}).get('title') or (hook or {}).get('firstPrompt') or 'Untitled chat'
        link = 'claude://claude.ai/epitaxy/' + sid if sid else None
        chats.append({
            'id': sid,
            'title': title,
            'cwd': r['cwd'], 'account': r['account'],
            'project': project_name(r['cwd']),
            'status': status,
            'why': why,
            'detail': detail,
            'seen': seen,
            'startedAt': r.get('createdAt'),
            'turnStartedAt': turn_open,
            'waitingSince': waiting_since,
            'lastActivityAt': edge,
            'link': link,
            'parentId': None,
        })
        add_agents(agents, found, sid, title, link)

    # Terminal chats only hook.py knows about. Those with a transcript come from terminal_chats().
    for sid, h in hooks.items():
        if sid in used or not in_project(h.get('cwd'), root) or transcripts.chat_path(sid):
            continue
        if h.get('status') == 'ended' or now - (h.get('updatedAt') or 0) > TERMINAL_CHAT_TTL_MS:
            continue
        st = h.get('status')
        status = {'working': 'working', 'waiting': 'waiting', 'failed': 'failed'}.get(st, 'done')
        title = h.get('title') or h.get('firstPrompt') or 'Terminal chat'
        chats.append({
            'id': sid,
            'title': title + ' (terminal)',
            'cwd': h.get('cwd'),
            'project': project_name(h.get('cwd')),
            'status': status,
            'why': h.get('why') if status == 'waiting' else None,
            'detail': (h.get('ask') if status == 'waiting' else h.get('why') if status == 'failed' else '') or '',
            'startedAt': h.get('startedAt'),
            'turnStartedAt': h.get('since') if status == 'working' else None,
            'waitingSince': h.get('since') if status == 'waiting' else None,
            'lastActivityAt': h.get('since') or h.get('updatedAt') or 0,
            'link': None,
            'parentId': None,
        })
        providers.SOURCES[sid] = ('Claude',None)
        add_agents(agents, hook_agents(h, [], True), sid, title, None)

    terminal = terminal_chats(recs, hooks, live, now)
    for c, path in terminal:
        if not in_project(c['cwd'], root):
            continue
        sid = c['id']
        providers.SOURCES[sid] = ('Claude',path)
        found = transcripts.agents_in(path, sid in live)[1]
        found += hook_agents(hooks.get(sid), found, sid in live)
        if c['status'] == 'done' and any(a['status'] == 'working' for a in found):
            c.update(status='working', why='agents')
        chats.append(c)
        add_agents(agents, found, sid, c['title'], None)

    extra, folders, warning = providers.codex(now)
    for c in chats:
        c['provider'] = 'Claude'
    accounts = metrics.accounts(recs, extra, terminal=any('account' not in c for c in chats))
    owner = metrics.terminal_account(accounts)
    for c in chats:
        c.setdefault('account', owner)
    chats.extend(c for c in extra if in_project(c['cwd'],root))
    agents.sort(key=lambda a: a['lastActivityAt'], reverse=True)
    running = sorted((a for a in agents if a['status'] == 'working'), key=lambda a: a['startedAt'])
    finished, count = [], {}
    for a in agents:
        if a['status'] != 'working':
            n = count[a['ownerId']] = count.get(a['ownerId'], 0) + 1
            if n <= MAX_FINISHED or a['status'] == 'failed':
                finished.append(a)
    for c in chats:
        if c['provider']=='Claude' or c['status']=='working':
            c['tokens']=metrics.session_tokens(c['id'])
        c['finishedAgents'] = count.get(c['id'], 0)
    DETAIL.update((a['id'], a) for a in agents)

    folders_all = projects(recs + folders + terminal_folders(terminal), live)
    canonical = {project_path(p['path']):p['path'] for p in folders_all}
    for c in chats:
        c['cwd'] = canonical.get(project_path(c['cwd']),c['cwd'])
    root = canonical.get(project_path(root), root)
    return {
        'version': 6,
        'accounts': accounts,
        'updatedAt': now,
        'root': root,
        'project': project_name(root) or 'All projects',
        'projects': folders_all,
        'chats': chats,
        'agents': [for_list(a) for a in running + finished],
        'error': warning,
    }


def board_json(project):
    with LOCK:
        for key in [k for k, (at, _) in BOARDS.items() if time.monotonic() - at >= SHARE_S]:
            del BOARDS[key]
        if project not in BOARDS:
            root = find_root(project)
            board = build(root) if root else {'error': 'No project matches', 'projects': all_projects()}
            BOARDS[project] = time.monotonic(), json.dumps(board).encode()
        return BOARDS[project][1]


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        # Accept only same-origin board requests for known Claude session IDs.
        host = self.headers.get('Host','')
        if (host not in ('127.0.0.1:'+str(ARGS.port),'localhost:'+str(ARGS.port))
                or self.headers.get('Origin') != 'http://'+host
                or self.headers.get('X-Session-Board') != 'open'
                or self.path != '/open-chat' or self.headers.get('Content-Length') != '42'):
            self.send(403,b'Invalid board request','text/plain')
            return
        sid=self.rfile.read(42).decode('ascii','replace')
        try:
            error=routing.open_chat(sid)
        except (OSError,subprocess.SubprocessError):
            error='Could not open this Claude profile. Check macOS Automation permissions.'
        self.send(409 if error else 200,error.encode(),'text/plain')

    def do_GET(self):
        # Prompts and outputs are private: refuse a web page that points its own domain at this port.
        if (self.headers.get('Host') or '').rsplit(':', 1)[0] not in ('127.0.0.1', 'localhost'):
            self.send(403, b'forbidden', 'text/plain')
            return
        url = urlsplit(self.path)
        path = url.path
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if path in ('/', '/index.html'):
            try:
                with open(os.path.join(HERE, 'index.html'), 'rb') as f:
                    self.send(200, f.read(), 'text/html; charset=utf-8')
            except OSError:
                self.send(500, b'index.html is missing', 'text/plain')
        elif path == '/status.json':
            usage.WANTED.set()
            try:
                code, body = 200, board_json(query.get('project'))
            except Exception as err:
                code, body = 500, json.dumps({'error': str(err)}).encode()
            try:
                self.send(code, body, 'application/json')
            except ConnectionError:
                pass    # the page was closed or reloaded before the answer
        elif path == '/preview.json':
            with LOCK:
                data = providers.preview(query.get('id'))
                data['tokens'] = metrics.session_tokens(query.get('id'))
            self.send(200, json.dumps(data).encode(), 'application/json')
        elif path == '/agent.json':
            aid = query.get('id') or ''
            with LOCK:
                if aid not in DETAIL:
                    build(find_root(query.get('project')) or ARGS.root)
                a = DETAIL.get(aid)
                body = json.dumps({k: a[k] for k in ('id', 'status', 'lastActivityAt', 'messages', 'steps', 'output')}
                                  if a else {'error': 'no such agent'}).encode()
            self.send(200 if a else 404, body, 'application/json')
        else:
            self.send(404, b'not found', 'text/plain')

    def log_message(self, *args):
        pass


def warm_up():
    """Read every open chat once, so the first page doesn't wait for it."""
    try:
        with LOCK:
            build('/')
    except Exception:
        pass


class BoardServer(ThreadingHTTPServer):
    # On Windows this option would let a second board share a port already in use.
    allow_reuse_address = os.name != 'nt'


def serve_until_stopped(http):
    """Serve for windows_service.py: hold .board-running until .board-stop appears."""
    ready, stop = os.path.join(HERE, '.board-running'), os.path.join(HERE, '.board-stop')
    held = None
    for _ in range(50):     # whoever is checking for a running board holds it for an instant
        held = hold(ready)
        if held:
            break
        time.sleep(.1)
    if not held:
        raise SystemExit('Session Board is already running.')
    http.timeout = .25
    with held:
        while not os.path.exists(stop):
            http.handle_request()


def main():
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    ap.add_argument('--port', type=int, default=47615)
    ap.add_argument('--managed', action='store_true', help=argparse.SUPPRESS)
    ARGS = ap.parse_args()
    threading.Thread(target=warm_up, daemon=True).start()
    threading.Thread(target=usage.watch, daemon=True).start()
    with BoardServer(('127.0.0.1', ARGS.port), Handler) as http:
        if ARGS.managed:
            serve_until_stopped(http)
        else:
            http.serve_forever()


if __name__ == '__main__':
    main()
