"""Reads what each agent was asked, is doing and answered, from Claude Code's
own transcripts in ~/.claude/projects. No hook is needed for this.

  <project>/<session>.jsonl                      the chat
  <project>/<session>/subagents/agent-<id>.jsonl one file per subagent
  <project>/<session>/subagents/agent-<id>.meta.json

These files aren't an official interface, so an app update can change them.
Files only grow, so each is read once and then only from where it left off.
"""
import datetime
from platform_support import process_alive
import glob
import json
import os
import re

CLAUDE = os.path.expanduser(os.environ.get('CLAUDE_CONFIG_DIR', '~/.claude'))
PROJECTS = os.path.join(CLAUDE, 'projects')
MAX_STEPS = 300
MAX_TEXT = 200000

# Another coding agent run from the shell in the background (Codex, claude -p, Gemini).
CLI_AGENT = re.compile(r'\bcodex\b[\s\S]*\bexec\b|\bclaude(?:\.exe|\.cmd)?\s+(?:-p|--print)\b|\bgemini(?:\.cmd)?\s+(?:-p|--prompt)\b')
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(.*?)\n\s*\2\b", re.S)
OUTPUT_FILE = re.compile(r'Output is being written to: ('
                         r'/(?:private/)?tmp/claude-[^\n]*?/tasks/\w+\.output|'
                         r'[A-Za-z]:[\\/][^\n]*?[\\/]claude[\\/-][^\n]*?[\\/]tasks[\\/]\w+\.output)')


def ms(stamp):
    try:
        return int(datetime.datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp() * 1000)
    except Exception:
        return 0


def clip(text, limit):
    text = ' '.join(str(text or '').split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


def cap(text):
    if len(text) <= MAX_TEXT:
        return text
    return text[:MAX_TEXT] + '\n\n[Cut here: %d more characters are in the transcript]' % (len(text) - MAX_TEXT)


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(b.get('text') or '' for b in content if isinstance(b, dict) and b.get('type') == 'text')
    return ''


def tag(text, name):
    m = re.search(r'<%s>(.*?)</%s>' % (name, name), text, re.S)
    return m.group(1).strip() if m else ''


def prompt_text(text):
    """What the person typed, or '' for a record that only looks like a prompt."""
    text = re.sub(r'<system-reminder>.*?</system-reminder>', '', text, flags=re.S).strip()
    if text.startswith('<command-message>'):    # a skill or custom command, which starts a turn
        return (tag(text, 'command-name') + ' ' + tag(text, 'command-args')).strip()
    if text.startswith('<bash-input>'):
        return '! ' + tag(text, 'bash-input')
    # A built-in command such as /clear, what one printed, or the app's own note.
    if text.startswith(('<command-name>', '<local-command-', '<bash-std', '<task-notification>', '[Request interrupted by user')):
        return ''
    return text


def describe(name, args):
    """A tool call as (what it is doing, the exact command, path or query)."""
    args = args if isinstance(args, dict) else {}
    path = str(args.get('file_path') or args.get('notebook_path') or args.get('path') or '')
    base = os.path.basename(path.rstrip('/'))
    if name in ('Bash', 'PowerShell'):
        cmd = str(args.get('command') or '')
        # Agents often start with a cd; what follows it says more.
        short = re.sub(r'^\s*cd\s+("[^"]*"|\'[^\']*\'|\S+)\s*(&&|;|\n)\s*', '', cmd)
        return args.get('description') or 'Running ' + clip(short, 80), cmd
    if name == 'Read':
        return 'Reading ' + base, path
    if name in ('Edit', 'MultiEdit', 'NotebookEdit'):
        return 'Editing ' + base, path
    if name == 'Write':
        return 'Writing ' + base, path
    if name in ('Grep', 'Glob'):
        return 'Searching for ' + clip(args.get('pattern'), 80), path
    if name == 'WebSearch':
        return 'Searching the web for ' + clip(args.get('query'), 80), ''
    if name == 'WebFetch':
        return 'Reading ' + clip(args.get('url'), 80), str(args.get('url') or '')
    if name in ('Agent', 'Task'):
        return 'Starting agent: ' + clip(args.get('description'), 80), ''
    if name == 'SendMessage':
        return 'Messaging an agent: ' + clip(args.get('summary'), 80), ''
    if name == 'Skill':
        return 'Using the %s skill' % args.get('skill'), ''
    label = name
    if name.startswith('mcp__'):
        label = ': '.join(p.replace('_', ' ') for p in name.split('__')[1:])
    return 'Using ' + label, clip(json.dumps(args), 400) if args else ''


class Tail:
    """Feeds each new complete line of a growing file to self.line()."""

    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.usage = {}
        self.counted = {}
        self.reset()

    def count(self,x):
        message = x.get('message') or {}
        usage = message.get('usage')
        key = message.get('id') or x.get('requestId') or x.get('uuid')
        if not usage or not key:
            return
        # Streaming chunks can repeat the same assistant message.
        amounts = self.counted.setdefault(key,{})
        for field in ('input_tokens','output_tokens','cache_read_input_tokens','cache_creation_input_tokens'):
            n = usage.get(field)
            old = amounts.get(field,0)
            if isinstance(n,int) and n > old:
                self.usage[field] = self.usage.get(field,0) + n-old
                amounts[field] = n


    def reset(self):
        pass

    def line(self, raw):
        raise NotImplementedError

    def update(self):
        try:
            size = os.path.getsize(self.path)
            if size < self.offset:
                self.offset = 0
                self.usage = {}
                self.counted.clear()
                self.reset()
            if size == self.offset:
                return
            with open(self.path, 'rb') as f:
                f.seek(self.offset)
                for raw in f:
                    if not raw.endswith(b'\n'):
                        break
                    self.offset += len(raw)
                    try:
                        self.line(raw)
                    except Exception:
                        pass  # one odd record must not hide the rest
        except OSError:
            pass


class AgentFile(Tail):
    """One subagent's transcript."""

    def reset(self):
        self.messages = []      # [{at, text}]: the prompt, then anything sent to it later
        self.steps = []
        self.open = {}          # tool id -> step still running
        self.spawned = set()    # tool ids of agents this one started
        self.tool_calls = 0
        self.output = ''
        self.note = ''
        self.finished = False
        self.started = self.last = 0

    def add_step(self, step):
        self.steps.append(step)
        del self.steps[:-MAX_STEPS]

    def received(self, at, text):
        self.messages.append({'at': at, 'text': cap(text)})
        self.finished = False

    def line(self, raw):
        if raw.startswith((b'{"type":"api-request', b'{"type":"call-started"')):
            return
        x = json.loads(raw)
        if x.get('type') == 'assistant':
            self.count(x)
        kind, at = x.get('type'), ms(x.get('timestamp') or '')
        if kind == 'attachment':
            a = x.get('attachment') or {}
            # Queued commands also carry copies of the user's chat messages; only the
            # coordinator's were sent to this agent.
            if a.get('type') == 'queued_command' and (a.get('origin') or {}).get('kind') == 'coordinator':
                self.received(at or self.last, text_of(a.get('prompt')))
            return
        if kind not in ('user', 'assistant'):
            return
        content = (x.get('message') or {}).get('content')
        self.last = max(self.last, at)
        if kind == 'user':
            results = [b for b in content if b.get('type') == 'tool_result'] if isinstance(content, list) else []
            for b in results:
                step = self.open.pop(b.get('tool_use_id'), None)
                if step:
                    step['endedAt'] = at
                    step['state'] = 'error' if b.get('is_error') else 'ok'
            # Instructions sent to a finished agent restart it, and arrive marked as from the coordinator.
            sent = (x.get('origin') or {}).get('kind') == 'coordinator'
            if not results and (sent or not x.get('isMeta')):
                text = text_of(content)
                if sent:
                    text = re.sub(r'^The coordinator sent a message while you were working:\n', '', text)
                if text.strip():
                    self.started = self.started or at
                    self.received(at, text)
            return
        self.started = self.started or at
        for b in content if isinstance(content, list) else []:
            if b.get('type') == 'text' and (b.get('text') or '').strip():
                self.note = b['text']
                if (x['message'].get('stop_reason')) == 'end_turn':
                    self.output, self.finished = cap(b['text']), True
                else:
                    self.add_step({'kind': 'note', 'label': clip(b['text'], 600), 'detail': '', 'at': at, 'state': 'ok'})
            elif b.get('type') == 'tool_use':
                args = b.get('input') or {}
                if b.get('name') == 'SubagentHandback':
                    self.output, self.finished = cap(str(args.get('message') or '')), True
                    continue
                if b.get('name') in ('Agent', 'Task'):
                    self.spawned.add(b.get('id'))
                self.finished = False
                self.tool_calls += 1
                label, detail = describe(b.get('name') or 'tool', args)
                step = {'kind': 'tool', 'label': clip(label, 200), 'detail': detail[:1500],
                        'at': at, 'endedAt': None, 'state': 'running'}
                self.open[b.get('id')] = step
                self.add_step(step)

    def current(self):
        if self.open:
            # Calls made together finish in order, so the oldest is the one it is waiting on.
            waiting = len(self.open) - 1
            return next(iter(self.open.values()))['label'] + (' (+%d more queued)' % waiting if waiting else '')
        last = next((s for s in reversed(self.steps) if s['kind'] == 'tool'), None)
        return 'Thinking, after: ' + last['label'] if last else 'Getting started'


class ChatFile(Tail):
    """The chat's own transcript: how its agents ended, and agents run from the shell."""

    def reset(self):
        self.cwd = ''
        self.first_prompt = ''
        self.watch = set()      # tool ids whose result we still want
        self.ends = {}          # tool id -> {at, status, text}
        self.cli = {}           # tool id -> an agent run from the shell
        self.questions = {}     # tool id -> (when it asked the user something, what), until answered
        self.title = self.auto_title = ''   # the name the user gave it, and Claude's own
        self.started = self.last = 0
        self.turn_open = 0      # when the unfinished turn began, or 0

    def line(self, raw):
        if raw.startswith((b'{"type":"api-request', b'{"type":"call-started"')):
            return
        if not self.cwd or not self.first_prompt:
            wanted = True
        else:
            wanted = (b'"usage"' in raw or b'<task-notification>' in raw or b'"name":"Agent"' in raw or b'"name":"Task"' in raw
                      or b'"name":"AskUserQuestion"' in raw
                      or b'"type":"user"' in raw and b'"tool_result"' not in raw
                      or b'[Request interrupted by user' in raw or b'"subtype":"turn_duration"' in raw
                      or raw.startswith((b'{"type":"custom-title"', b'{"type":"ai-title"'))
                      or b'"run_in_background":true' in raw or any(i in raw for i in self.watch))
        if not wanted:
            return
        x = json.loads(raw)
        if x.get('type') == 'assistant':
            self.count(x)
        kind, at = x.get('type'), ms(x.get('timestamp') or '')
        self.cwd = self.cwd or x.get('cwd') or ''
        if kind == 'queue-operation':
            if x.get('operation') == 'enqueue':
                self.notification(at, x.get('content'))
            return
        if kind == 'custom-title':
            self.title = clip(x.get('customTitle'), 100)
        elif kind == 'ai-title':
            self.auto_title = clip(x.get('aiTitle'), 100)
        elif kind == 'system' and x.get('subtype') == 'turn_duration':
            self.turn_open = 0
        if kind not in ('user', 'assistant'):
            return
        content = (x.get('message') or {}).get('content')
        if kind == 'user':
            text = text_of(content)
            if text.startswith('<task-notification>'):
                self.notification(at, text)
            elif not x.get('isMeta') and not x.get('isCompactSummary'):
                typed = prompt_text(text)
                self.first_prompt = self.first_prompt or clip(typed, 100)
                if text.lstrip().startswith('[Request interrupted by user'):
                    self.turn_open = 0
                elif typed and not typed.startswith('! ') and not x.get('isSidechain'):
                    self.turn_open = at
                    self.questions.clear()      # a new prompt leaves an old question behind
        elif not x.get('isSidechain'):
            going = x['message'].get('stop_reason') in (None, 'tool_use', 'pause_turn')
            self.turn_open = (self.turn_open or at) if going else 0
        self.started = self.started or at
        self.last = max(self.last, at)
        for b in content if isinstance(content, list) else []:
            if b.get('type') == 'tool_use':
                self.tool_use(b, at)
            elif b.get('type') == 'tool_result':
                self.tool_result(b, at, x.get('toolUseResult'))

    def tool_use(self, b, at):
        args = b.get('input') or {}
        if b.get('name') in ('Agent', 'Task'):
            self.watch.add(b['id'].encode())
        elif b.get('name') == 'AskUserQuestion':
            self.watch.add(b['id'].encode())
            asks = [q.get('question') for q in args.get('questions') or [] if isinstance(q, dict)]
            more = ' (+%d more)' % (len(asks) - 1) if len(asks) > 1 else ''
            self.questions[b['id']] = at, clip(asks[0] if asks else '', 200) + more
        elif b.get('name') in ('Bash', 'PowerShell') and args.get('run_in_background'):
            cmd = str(args.get('command') or '')
            if CLI_AGENT.search(cmd):
                bodies = [m.group(3) for m in HEREDOC.finditer(cmd)]
                self.watch.add(b['id'].encode())
                self.cli[b['id']] = {
                    'title': args.get('description') or 'Agent run from the shell',
                    'type': 'codex' if 'codex' in cmd else 'gemini' if 'gemini' in cmd else 'claude',
                    'prompt': max(bodies, key=len) if bodies else cmd,
                    'startedAt': at, 'outputFile': None,
                }

    def tool_result(self, b, at, extra):
        tid = b.get('tool_use_id') or ''
        if tid.encode() not in self.watch:
            return
        self.watch.discard(tid.encode())
        if self.questions.pop(tid, None) is not None:
            return
        text = text_of(b.get('content'))
        if tid in self.cli:
            m = OUTPUT_FILE.search(text)
            if m:
                self.cli[tid]['outputFile'] = m.group(1)
                return
        if isinstance(extra, dict) and extra.get('status') == 'async_launched':
            return
        self.ends[tid] = {'at': at, 'status': 'failed' if b.get('is_error') else 'done', 'text': text}

    def notification(self, at, text):
        if not isinstance(text, str) or not text.startswith('<task-notification>'):
            return
        tid, status = tag(text, 'tool-use-id'), tag(text, 'status')
        if tid and status:
            self.ends[tid] = {'at': at, 'text': tag(text, 'summary'),
                              'status': {'completed': 'done', 'failed': 'failed'}.get(status, 'stopped')}


_files = {}


def tail(cls, path):
    f = _files.get(path)
    if f is None:
        f = _files[path] = cls(path)
    f.update()
    return f


def live_sessions():
    """Claude Code's own record of each session whose process is running, by session id."""
    live = {}
    for p in glob.glob(os.path.join(CLAUDE, 'sessions', '*.json')):
        try:
            with open(p, encoding='utf-8-sig') as f:
                r = json.load(f)
            if not process_alive(int(r['pid'])):
                continue
            live[r['sessionId']] = r
        except Exception:
            pass
    return live


_paths = {}


def chat_path(session_id):
    known = _paths.get(session_id)
    if known and os.path.exists(known):
        return known
    found = glob.glob(os.path.join(PROJECTS, '*', glob.escape(session_id) + '.jsonl'))
    if found:
        _paths[session_id] = max(found, key=os.path.getmtime)
    return _paths.get(session_id) if found else None


def recent_chats(since_ms, live):
    """Transcripts touched since then, and those still running: {session id: path}."""
    found = {}
    try:
        folders = [e.path for e in os.scandir(PROJECTS) if e.is_dir()]
    except OSError:
        return {}
    for folder in folders:
        try:
            files = [(e.name[:-6], e.path, e.stat().st_mtime) for e in os.scandir(folder) if e.name.endswith('.jsonl')]
        except OSError:
            continue    # removed while reading
        for sid, path, touched in files:
            if (touched * 1000 >= since_ms or sid in live) and touched > found.get(sid, ('', 0))[1]:
                found[sid] = path, touched
    return {sid: path for sid, (path, _) in found.items()}


# What started the session, which Claude Code writes on most lines of its transcript.
ENTRYPOINT = re.compile(rb'"entrypoint":"([\w-]+)"')
BY_HAND = {b'cli', b'claude-vscode'}
_by_hand = {}   # path -> (size when read, or None once settled; the answer)


def by_hand(path):
    """Whether someone runs this chat in a terminal or editor, not `claude -p`, an SDK or the desktop app.

    Reads only the start and the end, so a long transcript to leave out costs little.
    """
    try:
        size = os.path.getsize(path)
        known = _by_hand.get(path)
        if known and known[0] in (None, size):
            return known[1]
        with open(path, 'rb') as f:
            first = next((m.group(1) for m in map(ENTRYPOINT.search, f) if m), None)
            f.seek(max(0, size - 65536))
            last = ENTRYPOINT.findall(f.read())[-1:]
    except OSError:
        return False
    # An older Claude Code doesn't say. A chat can also move, such as `claude -p --resume`.
    answer = first is None or not BY_HAND.isdisjoint([first] + last)
    _by_hand[path] = (None if first and answer else size), answer
    return answer


def read_output(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return cap(f.read(MAX_TEXT * 4))
    except OSError:
        return ''


def agents_in(path, alive):
    """Every agent the chat at path started, with full detail."""
    chat = tail(ChatFile, path)
    out, spawners = [], {}
    for p in glob.glob(os.path.join(glob.escape(path[:-6]), 'subagents', 'agent-*.jsonl')):
        try:
            with open(p[:-6] + '.meta.json', encoding='utf-8-sig') as f:
                meta = json.load(f)
        except Exception:
            meta = {}
        a = tail(AgentFile, p)
        title = meta.get('description') or meta.get('agentType') or 'Subagent'
        for tid in a.spawned:
            spawners[tid] = title
        end = chat.ends.get(meta.get('toolUseId'))
        # An end counts only if the agent did nothing after it: a finished agent can be sent more work.
        ended = end if end and end['at'] >= a.last - 1000 else None
        if a.finished:
            status = 'done'
        elif ended:
            status = ended['status']
        else:
            status = 'working' if alive else 'stopped'
        output = a.output if status == 'done' else ''
        if not output and ended:
            output = ended['text']
        out.append({
            'id': os.path.basename(p)[6:-6], 'toolUseId': meta.get('toolUseId'),
            'title': title, 'type': meta.get('agentType') or 'subagent', 'model': meta.get('model') or '',
            'status': status, 'startedAt': a.started, 'lastActivityAt': a.last,
            'endedAt': None if status == 'working' else a.last,
            'toolCalls': a.tool_calls, 'tokens': a.usage,
            'current': a.current() if status == 'working' else '',
            'lastStep': a.current().replace('Thinking, after: ', '') if status in ('stopped', 'failed') else '',
            'note': clip(a.note, 280) if status == 'working' else '',
            'messages': a.messages, 'steps': a.steps, 'output': output,
        })
    for a in out:
        a['startedBy'] = spawners.get(a['toolUseId'])
    for tid, c in chat.cli.items():
        end = chat.ends.get(tid)
        status = end['status'] if end else 'working' if alive else 'stopped'
        try:
            touched = int(os.path.getmtime(c['outputFile']) * 1000)
        except (OSError, TypeError):
            touched = c['startedAt']
        ended_at = end['at'] if end else touched
        out.append({
            'id': tid, 'toolUseId': tid, 'title': c['title'], 'type': c['type'], 'model': '',
            'status': status, 'startedAt': c['startedAt'],
            'lastActivityAt': end['at'] if end else touched,
            'endedAt': None if status == 'working' else ended_at,
            'toolCalls': None, 'current': 'Running in the shell' if status == 'working' else '',
            'lastStep': '', 'note': '', 'startedBy': None,
            'messages': [{'at': c['startedAt'], 'text': cap(c['prompt'])}], 'steps': [],
            'output': (read_output(c['outputFile']) if c['outputFile'] else '') or (end or {}).get('text') or '',
        })
    return chat, out
