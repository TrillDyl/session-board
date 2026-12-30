"""Per-account usage sign-ins. Synthetic data only."""
import json
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import metrics
import usage
from platform_support import with_env

SAID = 'Current session: 12% used · resets 6pm (America/New_York)\nCurrent week (all models): 34% used · resets Jan 5, 2027 at 8pm (America/New_York)\n'


class Logins(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, value in (('LOGINS', folder.name), ('LATEST', {}), ('SIGNED_IN', {}),
                            ('executable', lambda: 'claude')):
            patch = mock.patch.object(usage, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.work = Path('/x/Claude-Work')

    def claude(self, accounts, usage_reply=None, usage_fails=False):
        """Stand in for the CLI: config folder name ('' for the main one) -> organisation."""
        self.calls = []

        def run(cmd, env=None, check=False, **_):
            login = os.path.basename((env or {}).get('CLAUDE_CONFIG_DIR', ''))
            self.calls.append((login, cmd[1]))
            org = accounts.get(login)
            if check and (usage_fails if cmd[1] == '-p' else not org):
                raise subprocess.CalledProcessError(1, cmd)
            out = ({'loggedIn': bool(org), 'orgId': org} if cmd[1] == 'auth'
                   else usage_reply or {'local_command': 'usage', 'num_turns': 0, 'result': SAID})
            return mock.Mock(stdout=json.dumps(out).encode())
        patch = mock.patch.object(usage.subprocess, 'run', run)
        patch.start()
        self.addCleanup(patch.stop)

    def read_all(self):
        os.makedirs(os.path.join(usage.LOGINS, 'Claude-Work'), exist_ok=True)
        return [usage.refresh(name) for name in usage.logins()]

    def test_each_login_fills_its_own_account(self):
        self.claude({'': 'home', 'Claude-Work': 'job'})
        self.assertEqual(self.read_all(), [usage.EVERY, usage.EVERY])
        self.assertEqual(set(usage.LATEST), {'home', 'job'})
        self.assertEqual(usage.LATEST['job']['windows']['5 hours']['used'], 12)
        self.assertEqual(metrics.sign_in(self.work, {'job'}, ''), {})
        with mock.patch.object(metrics, 'document', return_value={}):
            self.assertTrue(metrics.claude_usage(self.work, {'job'})['live'])

    def test_signed_out_login_is_never_asked_for_usage(self):
        self.claude({'': 'home'})
        self.assertEqual(self.read_all(), [usage.EVERY, usage.SIGNED_OUT])
        self.assertEqual(self.calls, [('', 'auth'), ('', '-p'), ('Claude-Work', 'auth')])
        self.assertFalse(metrics.sign_in(self.work, {'job'}, '')['wrongLogin'])

    def test_wrong_account_is_reported_and_not_shown_as_work(self):
        self.claude({'': 'home', 'Claude-Work': 'home'})
        self.read_all()
        self.assertTrue(metrics.sign_in(self.work, {'job'}, '')['wrongLogin'])
        with mock.patch.object(metrics, 'document', return_value={}):
            self.assertEqual(metrics.claude_usage(self.work, {'job'}), {})

    def test_removed_login_offers_the_command_again(self):
        self.claude({'': 'home', 'Claude-Work': 'job'})
        self.read_all()
        os.rmdir(os.path.join(usage.LOGINS, 'Claude-Work'))
        self.assertIn('connect', metrics.sign_in(self.work, {'job'}, ''))

    def test_nothing_offered_before_the_first_look(self):
        self.assertEqual(metrics.sign_in(self.work, {'job'}, ''), {})

    def test_stops_if_usage_reaches_the_model(self):
        self.claude({'': 'home'}, {'local_command': None, 'num_turns': 1, 'result': SAID})
        with self.assertRaises(usage.Unsupported):
            usage.refresh()

    def test_failed_reading_is_retried_not_final(self):
        self.claude({'': 'home'}, {'is_error': True}, usage_fails=True)
        with self.assertRaises(subprocess.CalledProcessError):
            usage.refresh()

    def test_watcher_picks_up_a_login_made_while_it_runs(self):
        self.claude({'': 'home', 'Claude-Work': 'job'})
        clock, seen = [0], []

        def sleep(seconds):
            clock[0] += seconds
            seen.append(set(usage.LATEST))
            if len(seen) == 1:
                os.makedirs(os.path.join(usage.LOGINS, 'Claude-Work'))
            if len(seen) == 3:
                raise KeyboardInterrupt
        with mock.patch.object(usage.time, 'sleep', sleep), \
                mock.patch.object(usage.time, 'monotonic', lambda: clock[0]), \
                mock.patch.object(usage, 'WANTED'), self.assertRaises(KeyboardInterrupt):
            usage.watch()
        self.assertEqual(seen, [{'home'}, {'home', 'job'}, {'home', 'job'}])
        self.assertEqual(self.calls.count(('', '-p')), 1)      # the main login was not due again

    def test_command_is_safe_to_paste(self):
        folder, email = '/demo/Claude-My Job; x', "a'b@example.com"
        command = ['claude', 'auth', 'login', '--email', email]
        self.assertEqual(shlex.split(with_env('CLAUDE_CONFIG_DIR', folder, command, windows=False)),
                         ['CLAUDE_CONFIG_DIR=' + folder] + command)
        self.assertEqual(with_env('CLAUDE_CONFIG_DIR', 'C:\\Demo\\It\u2019s $x; y', command, windows=True),
                         "$old=$env:CLAUDE_CONFIG_DIR; $env:CLAUDE_CONFIG_DIR='C:\\Demo\\It\u2019\u2019s $x; y'; "
                         "claude auth login --email 'a''b@example.com'; $env:CLAUDE_CONFIG_DIR=$old")


if __name__ == '__main__':
    unittest.main()
