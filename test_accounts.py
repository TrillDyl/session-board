"""Any mix of Claude and Codex accounts, including one or none. Synthetic data only."""
import json
import os
import sqlite3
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


class Accounts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        for owner, name, value in (
                (metrics, 'profile_roots', lambda: [self.home/'apps']), (metrics, 'CLI', self.home/'.claude.json'),
                (providers, 'HOME', self.home/'codex'), (usage, 'LATEST', {}), (usage, 'SIGNED_IN', {}),
                (usage, 'LOGINS', str(self.home/'logins')), (usage, 'executable', lambda: '/demo/claude'),
                (transcripts, 'CLAUDE', str(self.home)), (transcripts, 'PROJECTS', str(self.home/'projects')),
                (server, 'STATE_DIR', str(self.home/'state'))):
            change = patch.object(owner, name, value)
            change.start()
            self.addCleanup(change.stop)

    def desktop(self, folder, user):
        chats = self.home/'apps'/folder/'claude-code-sessions'/user/(user+'-org')
        chats.mkdir(parents=True)
        (self.home/'apps'/folder/'config.json').write_text(json.dumps(dict(lastKnownAccountUuid=user)))
        (chats/'local_demo.json').write_text(json.dumps(dict(sessionId='local_'+user, cwd='/demo', lastActivityAt=1)))

    def cli(self, user):
        (self.home/'.claude.json').write_text(json.dumps(dict(oauthAccount=dict(
            accountUuid=user, organizationUuid=user+'-org', emailAddress=user+'@example.com'))))
        usage.SIGNED_IN[usage.MAIN] = user+'-org'
        usage.LATEST[user+'-org'] = dict(at=5, windows={'5 hours': dict(used=12)}, live=True)

    def terminal_chat(self):
        (self.home/'state').mkdir()
        (self.home/'state/t.json').write_text(json.dumps(dict(
            sessionId='t', cwd='/demo', status='working', updatedAt=int(time.time()*1000))))

    def codex(self):
        (self.home/'codex').mkdir()
        db = sqlite3.connect(self.home/'codex/state_5.sqlite')
        db.execute('CREATE TABLE threads(id,cwd,title,created_at,updated_at,rollout_path,archived,source)')
        db.execute("INSERT INTO threads VALUES('demo','/demo','Test',1,2,'',0,'desktop')")
        db.commit()
        db.close()

    def board(self):
        built = server.build('/')
        return [(a['app'], a['name']) for a in built['accounts']], built

    def test_nothing_yet(self):
        self.assertEqual(self.board()[0], [])

    def test_one_claude_account_in_the_app(self):
        self.desktop('Claude', 'ann')
        self.assertEqual(self.board()[0], [('Claude', 'Claude')])

    def test_app_and_terminal_on_the_same_account_are_one(self):
        self.desktop('Claude', 'ann')
        self.cli('ann')
        self.terminal_chat()
        names, built = self.board()
        self.assertEqual(names, [('Claude', 'Claude')])
        self.assertEqual({c['account'] for c in built['chats']}, {'claude-ann'})
        self.assertTrue(built['accounts'][0]['live'])
        self.assertNotIn('connect', built['accounts'][0])

    def test_one_claude_account_in_the_terminal_only(self):
        self.cli('ann')
        self.terminal_chat()
        names, built = self.board()
        self.assertEqual(names, [('Claude', 'Claude')])
        self.assertEqual(built['accounts'][0]['windows']['5 hours']['used'], 12)
        self.assertEqual(built['accounts'][0]['email'], 'ann@example.com')
        self.assertEqual(built['chats'][0]['account'], 'claude-ann')

    def test_terminal_without_a_named_account(self):
        self.terminal_chat()        # for example an API key
        names, built = self.board()
        self.assertEqual(names, [('Claude', 'Claude')])
        self.assertEqual(built['chats'][0]['account'], 'Claude')

    def test_signed_out_terminal_is_not_an_account(self):
        self.cli('ann')
        usage.SIGNED_IN[usage.MAIN] = ''
        self.assertEqual(self.board()[0], [])

    def test_codex_only(self):
        self.codex()
        names, built = self.board()
        self.assertEqual(names, [('Codex', 'Codex')])
        self.assertEqual([c['provider'] for c in built['chats']], ['Codex'])

    def test_leftover_codex_folder_is_not_an_account(self):
        self.desktop('Claude', 'ann')
        (self.home/'codex').mkdir()
        self.assertEqual(self.board()[0], [('Claude', 'Claude')])
        (self.home/'codex/auth.json').write_text('{}')
        self.assertEqual(self.board()[0], [('Claude', 'Claude'), ('Codex', 'Codex')])

    def test_one_of_each(self):
        self.desktop('Claude', 'ann')
        self.codex()
        self.assertEqual(self.board()[0], [('Claude', 'Claude'), ('Codex', 'Codex')])

    def test_several_claude_accounts(self):
        self.desktop('Claude', 'ann')
        self.desktop('Claude-Studio', 'bob')
        self.cli('cat')             # the terminal uses a third one
        self.terminal_chat()
        names, built = self.board()
        self.assertEqual(names, [('Claude', 'Main'), ('Claude', 'Studio'), ('Claude', 'Claude Code')])
        owners = {c['id']: c['account'] for c in built['chats']}
        self.assertEqual(owners, {'local_ann': 'claude-ann', 'local_bob': 'claude-bob', 't': 'claude-cat'})
        live = [a['id'] for a in built['accounts'] if a.get('live')]
        self.assertEqual(live, ['claude-cat'])      # never shown under another account

    def test_missing_claude_code_is_reported(self):
        self.desktop('Claude', 'ann')
        with patch.object(usage, 'executable', lambda: None):
            self.assertTrue(self.board()[1]['accounts'][0]['noCli'])


class FindClaudeCode(unittest.TestCase):
    def test_found_outside_the_service_path(self):
        with tempfile.TemporaryDirectory() as root:
            exe = Path(root)/('claude.exe' if os.name == 'nt' else 'claude')
            exe.write_text('')
            exe.chmod(0o755)
            with patch.dict(os.environ, PATH=os.path.join(root, 'none')):
                with patch.object(usage, 'PLACES', []):
                    self.assertIsNone(usage.executable())
                with patch.object(usage, 'PLACES', [root]):
                    self.assertEqual(Path(usage.executable()), exe)


if __name__ == '__main__':
    unittest.main()
