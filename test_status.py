"""What the board says about a chat, and what hook.py records. Synthetic data only."""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import hook
import server
import transcripts

NOW = int(time.time() * 1000)
MIN = 60 * 1000


def stamp(at):
    return datetime.datetime.fromtimestamp(at / 1000, datetime.timezone.utc).isoformat().replace('+00:00', 'Z')


def user(at, text, **more):
    return dict(type='user', timestamp=stamp(at), cwd='/demo', entrypoint='cli', message={'content': text}, **more)


def lines(rows):
    """As Claude Code writes them: the reader looks for exact text such as "name":"Agent"."""
    return ''.join(json.dumps(r, separators=(',', ':')) + '\n' for r in rows)


def says(at, text, stop='end_turn'):
    return dict(type='assistant', timestamp=stamp(at),
                message={'id': 'm%d' % at, 'stop_reason': stop, 'usage': {'output_tokens': 1},
                         'content': [{'type': 'text', 'text': text}]})


def uses(at, name, args, tid='tool1'):
    return dict(type='assistant', timestamp=stamp(at),
                message={'id': tid, 'stop_reason': 'tool_use', 'usage': {'output_tokens': 1},
                         'content': [{'type': 'tool_use', 'id': tid, 'name': name, 'input': args}]})


class Board(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.records = []
        for name in ('projects/demo', 'sessions', 'state'):
            (self.home / name).mkdir(parents=True)
        for target, name, value in (
                (transcripts, 'CLAUDE', str(self.home)), (transcripts, 'PROJECTS', str(self.home / 'projects')),
                (transcripts, '_files', {}), (transcripts, '_paths', {}), (transcripts, '_by_hand', {}),
                (server, 'STATE_DIR', str(self.home / 'state')), (server, 'ARGS', types.SimpleNamespace(root='/')),
                (server, 'DETAIL', {}), (server, 'records', lambda: self.records),
                (server.providers, 'SOURCES', {}), (server.providers, 'codex', lambda now: ([], [], None)),
                (server.metrics, 'accounts', lambda *a, **k: [])):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def app(self, sid='s1', **more):
        """A chat in the Claude app. Its last turn ended 5 minutes ago and nobody has looked since."""
        r = dict(sessionId='local_' + sid, cliSessionId=sid, title='Chat', cwd='/demo', account='claude-1', org='o',
                 createdAt=NOW - 60 * MIN, lastTurnEdgeAt=NOW - 5 * MIN, lastFocusedAt=NOW - 9 * MIN,
                 lastAssistantUuid='last')
        r.update(more)
        self.records.append(r)

    def running(self, status, sid='s1', since=NOW - MIN, pid=None):
        (self.home / 'sessions' / (sid + '.json')).write_text(json.dumps(
            dict(pid=pid or os.getpid(), sessionId=sid, status=status, statusUpdatedAt=since)))

    def transcript(self, *rows, sid='s1'):
        path = self.home / 'projects/demo' / (sid + '.jsonl')
        path.write_text(lines(rows))
        return path

    def agent(self, *rows, sid='s1'):
        folder = self.home / 'projects/demo' / sid / 'subagents'
        folder.mkdir(parents=True)
        (folder / 'agent-a1.jsonl').write_text(lines(rows))
        (folder / 'agent-a1.meta.json').write_text(json.dumps(dict(description='Helper', toolUseId='t9')))

    def hooked(self, sid='s1', **state):
        (self.home / 'state' / (sid + '.json')).write_text(json.dumps(
            dict(dict(sessionId=sid, cwd='/demo', updatedAt=NOW), **state)))

    def chat(self):
        chats = server.build('/')['chats']
        self.assertEqual(len(chats), 1)
        return chats[0]

    def status(self):
        c = self.chat()
        return c['status'], c['why'], c['detail']

    # Running or not

    def test_running_chat_is_working_without_turnOpenAt(self):
        self.app()
        self.transcript(user(NOW - 4 * MIN, 'go'))
        self.running('busy')
        c = self.chat()
        self.assertEqual((c['status'], c['turnStartedAt']), ('working', transcripts.ms(stamp(NOW - 4 * MIN))))
        self.assertEqual(server.build('/')['projects'][0]['working'], 1)

    def test_older_app_with_turnOpenAt_still_works(self):
        self.app(turnOpenAt=NOW - 2 * MIN)
        self.assertEqual(self.chat()['turnStartedAt'], NOW - 2 * MIN)

    def test_idle_chat_is_your_turn_until_looked_at(self):
        self.app()
        self.running('idle')
        self.assertEqual(self.status()[0], 'unread')
        self.records[0]['lastFocusedAt'] = NOW
        self.assertEqual(self.status()[0], 'done')

    def test_session_file_left_by_a_dead_process_is_ignored(self):
        gone = subprocess.Popen([sys.executable, '-c', ''])
        gone.wait()
        self.app()
        self.running('busy', pid=gone.pid)
        self.assertEqual(self.status()[0], 'unread')

    def test_unread_chat_is_working_while_its_agents_are(self):
        self.app()
        self.transcript(user(NOW - 9 * MIN, 'go'), says(NOW - 5 * MIN, 'Started a helper'))
        self.running('idle')
        self.agent(user(NOW - 6 * MIN, 'help'), uses(NOW - MIN, 'Read', {'file_path': '/a'}))
        self.assertEqual(self.status()[:2], ('working', 'agents'))

    def test_stuck_agent_does_not_hide_an_unread_reply(self):
        self.app()
        self.transcript(user(NOW - 90 * MIN, 'go'), says(NOW - 5 * MIN, 'Here you are'))
        self.running('idle')
        self.agent(user(NOW - 80 * MIN, 'help'), uses(NOW - 70 * MIN, 'Read', {'file_path': '/a'}))
        self.assertEqual(self.status()[0], 'unread')

    # Blocked on you

    def blocked(self, **more):
        return dict(dict(status_category='blocked', needs_action='Pick a colour', summarizes_uuid='last'), **more)

    def test_blocked_chat_stays_out_of_done_and_says_why(self):
        self.app(postTurnSummary=self.blocked(), lastFocusedAt=NOW)
        c = self.chat()
        self.assertEqual((c['status'], c['detail'], c['seen']), ('blocked', 'Pick a colour', True))

    def test_summary_of_an_earlier_reply_is_ignored(self):
        self.app(postTurnSummary=self.blocked(summarizes_uuid='older'))
        self.assertEqual(self.status(), ('unread', None, ''))

    def test_answered_chat_is_no_longer_blocked(self):
        self.app(postTurnSummary=self.blocked())
        self.running('busy')
        self.assertEqual(self.status()[0], 'working')

    def test_other_or_odd_summaries_change_nothing(self):
        self.app()
        for summary in (None, 'text', {}, self.blocked(status_category='completed')):
            self.records[0]['postTurnSummary'] = summary
            self.assertEqual(self.status()[0], 'unread')

    # Failures

    def test_failure_is_seen_without_the_hook(self):
        self.app(error='API Error: Rate limit reached', errorAt=NOW - 5 * MIN)
        self.assertEqual(self.status(), ('failed', None, 'API Error: Rate limit reached'))

    def test_error_from_an_earlier_turn_is_over(self):
        self.app(error='API Error', errorAt=NOW - 30 * MIN)
        self.assertEqual(self.status()[0], 'unread')

    def test_failure_from_the_hook_gives_its_reason(self):
        self.app()
        self.hooked(status='failed', since=NOW - 5 * MIN, why='Signed out')
        self.assertEqual(self.status(), ('failed', None, 'Signed out'))

    # Questions and approvals

    def test_open_question_is_shown(self):
        self.app()
        self.transcript(user(NOW - 4 * MIN, 'go'), uses(NOW - 3 * MIN, 'AskUserQuestion', {
            'questions': [{'question': 'Red or blue?'}, {'question': 'Size?'}]}))
        self.running('busy')
        self.assertEqual(self.status(), ('waiting', 'question', 'Red or blue? (+1 more)'))

    def test_new_prompt_leaves_an_old_question_behind(self):
        self.transcript(user(NOW - 90 * MIN, 'go'), uses(NOW - 80 * MIN, 'AskUserQuestion', {
            'questions': [{'question': 'Red or blue?'}]}), user(NOW - MIN, 'never mind, carry on'))
        self.running('busy')
        self.assertEqual(self.status()[0], 'working')

    def test_approval_from_the_hook_says_what_for(self):
        self.app()
        self.transcript(user(NOW - 4 * MIN, 'go'))
        self.running('busy')
        self.hooked(status='waiting', since=NOW - MIN, why='approval', ask='Bash: Push the branch')
        self.assertEqual(self.status(), ('waiting', 'approval', 'Bash: Push the branch'))

    def test_waiting_session_counts_without_the_hook(self):
        self.app()
        self.transcript(user(NOW - 4 * MIN, 'go'))
        self.running('waiting')
        self.assertEqual(self.status()[0], 'waiting')

    # Terminal chats the hook also knows

    def test_killed_terminal_chat_is_not_working(self):
        self.transcript(user(NOW - 30 * MIN, 'go'))
        self.hooked(status='working', since=NOW - 30 * MIN,
                    agents={'x': dict(status='working', startedAt=NOW - 29 * MIN)})
        self.assertEqual(self.status()[0], 'done')
        self.assertEqual([a['status'] for a in server.build('/')['agents']], ['stopped'])

    def test_open_terminal_chat_stays_listed_after_a_quiet_day(self):
        path = self.transcript(user(NOW - 1500 * MIN, 'go'), says(NOW - 1490 * MIN, 'Done'))
        os.utime(path, (time.time() - 90000,) * 2)
        self.running('idle')
        self.hooked(status='finished', since=NOW - 1490 * MIN, updatedAt=NOW - 1490 * MIN)
        self.assertEqual(self.status()[0], 'done')
        self.assertEqual([p['name'] for p in server.build('/')['projects']], ['demo'])

    def test_terminal_approval_comes_from_the_hook(self):
        self.transcript(user(NOW - 4 * MIN, 'go'))
        self.running('busy')
        self.hooked(status='waiting', since=NOW - MIN, why='approval', ask='Bash: ls')
        self.assertEqual(self.status(), ('waiting', 'approval', 'Bash: ls'))


class Hook(unittest.TestCase):
    def setUp(self):
        self.s, self.now = {}, 0
        self.send('UserPromptSubmit', prompt='go')

    def send(self, event, agent=None, after=5000, **more):
        self.now += after
        hook.apply(self.s, dict(more, hook_event_name=event, **({'agent_id': agent} if agent else {})), self.now)
        self.s = json.loads(json.dumps(self.s))     # as it is between two events
        return self.s['status']

    def call(self, tid, command, agent=None, ask=True, after=5000):
        args = dict(tool_name='Bash', tool_input={'command': command}, agent=agent)
        self.send('PreToolUse', tool_use_id=tid, after=after, **args)
        if ask:
            self.send('PermissionRequest', after=10, **args)
        return dict(args, tool_use_id=tid)

    def test_one_approval_does_not_hide_another(self):
        a, b = self.call('1', 'push', 'A'), self.call('2', 'pull', 'B')
        self.assertEqual(self.send('PostToolUse', **b), 'waiting')
        self.assertEqual(self.s['ask'], 'Bash: push')
        self.assertEqual(self.send('PostToolUse', **a), 'working')

    def test_answering_the_first_shows_the_second(self):
        a = self.call('1', 'push', 'A')
        self.call('2', 'pull', 'B')
        self.send('PostToolUse', **a)
        self.assertEqual((self.s['status'], self.s['ask']), ('waiting', 'Bash: pull'))

    def test_parallel_call_finishing_does_not_hide_an_approval(self):
        other = self.call('1', 'ls', ask=False)
        self.call('2', 'push', after=10)
        self.assertEqual(self.send('PostToolUse', **other), 'waiting')

    def test_approval_with_changed_input_is_answered(self):
        self.call('1', 'push')
        self.assertEqual(self.send('PostToolUse', tool_use_id='1', tool_name='Bash',
                                   tool_input={'command': 'push --dry-run'}), 'working')

    def test_same_command_twice_is_two_approvals(self):
        a = self.call('1', 'push', 'A')
        b = self.call('2', 'push', 'A', after=10)
        self.assertEqual(self.send('PostToolUse', **a), 'waiting')
        self.assertEqual(self.send('PostToolUse', **b), 'working')

    def test_declined_approval_ends_when_the_agent_moves_on(self):
        self.call('1', 'push')
        self.call('2', 'ls', ask=False)
        self.assertEqual(self.s['status'], 'working')

    def test_question_is_not_also_an_approval(self):
        args = dict(tool_name='AskUserQuestion', tool_input={'questions': [{'question': 'Red or blue?'}]})
        self.send('PreToolUse', tool_use_id='1', **args)
        self.send('PermissionRequest', **args)
        self.send('Notification', notification_type='permission_prompt')
        self.assertEqual((self.s['why'], self.s['ask'], len(self.s['waits'])), ('question', 'Red or blue?', 1))
        self.assertEqual(self.send('PostToolUse', tool_use_id='1', tool_name='AskUserQuestion',
                                   tool_input={'questions': [], 'answers': {}}), 'working')

    def test_background_agent_still_waits_after_the_turn_ends(self):
        a = self.call('1', 'push', 'A')
        self.assertEqual(self.send('Stop'), 'waiting')
        self.assertEqual(self.send('PostToolUse', **a), 'working')

    def test_interrupt_and_end_clear_everything(self):
        self.call('1', 'push', 'A')
        self.assertEqual(self.send('Interrupt'), 'finished')
        self.send('SubagentStart', 'A')
        self.assertEqual(self.send('SessionEnd'), 'ended')
        self.assertEqual(self.s['agents']['A']['status'], 'done')
        self.assertEqual(self.send('SessionStart'), 'idle')

    def test_tool_input_is_not_saved(self):
        self.send('PreToolUse', tool_use_id='1', tool_name='Write', tool_input={'file_path': '/a', 'content': 'private words'})
        self.assertNotIn('private words', json.dumps(self.s))

    def test_state_from_an_older_hook_is_accepted(self):
        self.s = dict(sessionId='s', status='waiting', waitingFor='main', why='approval', since=1, agents={})
        self.assertEqual(self.send('PostToolUse', tool_name='Bash', tool_input={}), 'working')

    def test_script_records_an_event_and_stays_silent(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / 'hook.py'
            script.write_text(Path(hook.__file__).read_text())
            for event in ('{"session_id": "s", "hook_event_name": "UserPromptSubmit", "prompt": "hi", "cwd": "/demo"}', 'not json'):
                done = subprocess.run([sys.executable, str(script)], input=event.encode(), capture_output=True)
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b'', b''))
            self.assertEqual(json.loads((Path(folder) / 'state/s.json').read_text())['status'], 'working')


if __name__ == '__main__':
    unittest.main()
