"""Claude Code chats run in a terminal, with no hook. Synthetic data only."""
import datetime
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import metrics
import providers
import server
import transcripts
import usage

NOW = time.time()


class Terminal(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        for owner, name, value in (
                (metrics, 'profile_roots', lambda: [self.home/'apps']), (metrics, 'CLI', self.home/'.claude.json'),
                (providers, 'HOME', self.home/'codex'), (usage, 'LATEST', {}), (usage, 'SIGNED_IN', {}),
                (usage, 'executable', lambda: '/demo/claude'),
                (transcripts, 'CLAUDE', str(self.home)), (transcripts, 'PROJECTS', str(self.home/'projects')),
                (transcripts, '_files', {}), (transcripts, '_paths', {}), (transcripts, '_by_hand', {}),
                (server, 'STATE_DIR', str(self.home/'state'))):
            change = patch.object(owner, name, value)
            change.start()
            self.addCleanup(change.stop)

    def write(self, sid, *rows, entrypoint='cli', cwd='/demo/atlas', ago=60):
        """A transcript in the order Claude Code writes it. rows: (type, content or fields)."""
        path = self.home/'projects'/cwd.replace('/', '-')/(sid+'.jsonl')
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.fromtimestamp(NOW-ago, datetime.timezone.utc).isoformat()
        with open(path, 'a') as f:
            f.write(json.dumps(dict(type='mode', mode='normal', sessionId=sid), separators=(',', ':'))+'\n')
            for kind, body in rows:
                x = dict(type=kind)
                x.update(body if kind not in ('user', 'assistant') else {})
                if kind == 'user':
                    x['message'] = dict(role='user', content=body)
                elif kind == 'assistant':
                    x['message'] = dict(id='m%d' % f.tell(), role='assistant', stop_reason=body,
                                        content=[dict(type='text', text='Demo reply')], usage=dict(output_tokens=4))
                if kind in ('user', 'assistant', 'system'):
                    x.update(timestamp=stamp, entrypoint=entrypoint, cwd=cwd, sessionId=sid)
                f.write(json.dumps(x, separators=(',', ':'))+'\n')
        os.utime(path, (NOW-ago, NOW-ago))
        return path

    def open_session(self, sid, **fields):
        (self.home/'sessions').mkdir(exist_ok=True)
        (self.home/'sessions'/(sid+'.json')).write_text(json.dumps(dict(pid=os.getpid(), sessionId=sid, **fields)))

    def desktop(self, sid, **fields):
        chats = self.home/'apps/Claude/claude-code-sessions/ann/org'
        chats.mkdir(parents=True, exist_ok=True)
        (chats/('local_'+sid+'.json')).write_text(json.dumps(dict(
            dict(sessionId='local_'+sid, cliSessionId=sid, cwd='/demo/atlas', title='Desktop chat', lastActivityAt=1), **fields)))

    def chats(self, root='/'):
        return {c['id']: c for c in server.build(root)['chats']}

    def test_plain_chat(self):
        self.write('plain', ('user', 'Plan the demo menu'), ('assistant', 'end_turn'))
        built = server.build('/')
        chat, = built['chats']
        self.assertEqual((chat['id'], chat['title'], chat['status'], chat['project']),
                         ('plain', 'Plan the demo menu (terminal)', 'done', 'atlas'))
        self.assertEqual(chat['lastActivityAt'], int((NOW-60)*1000))
        self.assertEqual(chat['tokens'], {'output_tokens': 4})
        self.assertEqual(chat['account'], 'Claude')
        self.assertEqual([(p['name'], p['chats'], p['working']) for p in built['projects']], [('atlas', 1, 0)])
        self.assertEqual(built['agents'], [])

    def test_found_by_project(self):
        self.write('a', ('user', 'One'), ('assistant', 'end_turn'))
        self.write('b', ('user', 'Two'), ('assistant', 'end_turn'), cwd='/demo/harbor')
        self.assertEqual(server.find_root('Harbor'), '/demo/harbor')
        self.assertEqual(list(self.chats('/demo/harbor')), ['b'])

    def test_status_reported_by_claude_code(self):
        self.write('a', ('user', 'Check the menu'))
        for says, status in (('busy', 'working'), ('waiting', 'waiting'), ('idle', 'done')):
            self.open_session('a', status=says, statusUpdatedAt=5)
            self.assertEqual(self.chats()['a']['status'], status)
        self.assertEqual(server.build('/')['projects'][0]['working'], 0)

    def test_status_from_the_transcript_alone(self):
        self.open_session('a')
        steps = ((('user', 'Check the menu'), 'working'), (('assistant', 'tool_use'), 'working'),
                 (('assistant', 'end_turn'), 'done'), (('user', 'Again'), 'working'),
                 (('user', [dict(type='text', text='[Request interrupted by user]')]), 'done'),
                 (('user', '<command-name>/cost</command-name>'), 'done'),
                 (('user', 'Once more'), 'working'), (('system', dict(subtype='turn_duration')), 'done'))
        for row, status in steps:
            self.write('a', row)
            self.assertEqual(self.chats()['a']['status'], status, row)

    def test_question_is_waiting(self):
        self.write('a', ('user', 'Pick a colour'))
        path = self.write('a')
        with open(path, 'a') as f:
            f.write(json.dumps(dict(type='assistant', timestamp='2026-01-02T03:04:05Z', message=dict(
                stop_reason='tool_use', content=[dict(type='tool_use', id='q', name='AskUserQuestion', input={})])),
                separators=(',', ':'))+'\n')
        self.open_session('a')
        chat = self.chats()['a']
        self.assertEqual((chat['status'], chat['why'], chat['waitingSince']),
                         ('waiting', 'question', transcripts.ms('2026-01-02T03:04:05Z')))

    def test_closed_mid_turn_is_done(self):
        self.write('a', ('user', 'Check the menu'), ('assistant', 'tool_use'))
        self.assertEqual(self.chats()['a']['status'], 'done')

    def test_old_chat_shows_only_while_open(self):
        self.write('a', ('user', 'Last week'), ('assistant', 'end_turn'), ago=7*86400)
        self.assertEqual(self.chats(), {})
        self.open_session('a', status='idle')
        self.assertEqual(self.chats()['a']['status'], 'done')

    def test_titles(self):
        self.write('a', ('user', '<command-message>plan</command-message>\n<command-name>/plan</command-name>\n'
                                 '<command-args>the menu</command-args>'))
        self.assertEqual(self.chats()['a']['title'], '/plan the menu (terminal)')
        self.write('a', ('ai-title', dict(aiTitle='Menu plan')))
        self.assertEqual(self.chats()['a']['title'], 'Menu plan (terminal)')
        self.write('a', ('custom-title', dict(customTitle='Demo menu')), ('ai-title', dict(aiTitle='Other')))
        self.assertEqual(self.chats()['a']['title'], 'Demo menu (terminal)')

    def test_nothing_asked_yet_is_not_a_chat(self):
        self.write('a', ('user', '<command-name>/clear</command-name>'),
                   ('system', dict(subtype='local_command', content='<local-command-stdout></local-command-stdout>')))
        self.open_session('a', status='idle')
        self.assertEqual(self.chats(), {})

    def test_agents_still_show(self):
        path = self.write('a', ('user', 'Use an agent'), ('assistant', 'end_turn'))
        folder = path.with_suffix('')/'subagents'
        folder.mkdir(parents=True)
        (folder/'agent-x.jsonl').write_text(json.dumps(dict(
            type='user', timestamp='2026-01-02T03:04:05Z', message=dict(content='Look around')))+'\n')
        self.open_session('a', status='idle')
        built = server.build('/')
        self.assertEqual([(c['status'], c['why']) for c in built['chats']], [('working', 'agents')])
        self.assertEqual([a['ownerId'] for a in built['agents']], ['a'])

    def test_chat_the_desktop_app_records_shows_once(self):
        self.write('a', ('user', 'Plan the demo menu'), ('assistant', 'end_turn'))      # began in a terminal
        self.desktop('a')
        self.assertEqual([c['title'] for c in self.chats().values()], ['Desktop chat'])
        self.desktop('a', cwd='/demo/harbor')       # the app has it under another folder
        self.assertEqual(self.chats('/demo/atlas'), {})
        self.desktop('a', isArchived=True)
        self.assertEqual(self.chats(), {})

    def test_desktop_transcript_without_a_record_is_not_terminal(self):
        self.write('old', ('user', 'Earlier part'), ('assistant', 'end_turn'), entrypoint='claude-desktop')
        self.assertEqual(self.chats(), {})

    def test_headless_runs_are_left_out(self):
        self.write('run', ('user', 'Summarise the menu'), ('assistant', 'end_turn'), entrypoint='sdk-cli')
        self.write('usage', ('user', '/usage'), entrypoint='sdk-cli', cwd=server.HERE)
        self.write('sdk', ('user', 'x'*200000), ('assistant', 'tool_use'), entrypoint='sdk-py')
        self.open_session('sdk', status='busy')
        built = server.build('/')
        self.assertEqual((built['chats'], built['projects']), ([], []))
        self.assertEqual(transcripts._files, {})        # left out without reading them through

    def test_headless_run_with_a_hook_is_left_out(self):
        self.write('run', ('user', 'Summarise the menu'), entrypoint='sdk-cli')
        self.write('mine', ('user', 'Plan the demo menu'))
        (self.home/'state').mkdir()
        for sid in ('run', 'mine'):
            (self.home/'state'/(sid+'.json')).write_text(json.dumps(dict(
                sessionId=sid, cwd='/demo/atlas', status='working', updatedAt=int(NOW*1000))))
        self.assertEqual(list(self.chats()), ['mine'])

    def test_terminal_chat_continued_headless_stays(self):
        self.write('a', ('user', 'Plan the demo menu'), ('assistant', 'end_turn'))
        self.write('a', ('user', 'And a summary'), ('assistant', 'end_turn'), entrypoint='sdk-cli')
        self.assertEqual(list(self.chats()), ['a'])

    def test_headless_run_continued_by_hand_appears(self):
        self.write('a', ('user', 'Plan the demo menu'), ('assistant', 'end_turn'), entrypoint='sdk-cli')
        self.assertEqual(self.chats(), {})
        self.write('a', ('user', 'Now with me'))
        self.assertEqual(list(self.chats()), ['a'])


if __name__ == '__main__':
    unittest.main()
