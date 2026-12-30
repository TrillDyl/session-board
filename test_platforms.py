"""Synthetic data only. No local app installation required."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.request import urlopen

import metrics
import platform_support as support
import providers
import server
import transcripts
import usage


class PlatformTests(unittest.TestCase):
    def test_paths(self):
        self.assertTrue(support.in_project(r'C:\Demo\Atlas','/'))
        self.assertTrue(support.in_project(r'\\?\C:\Demo\Atlas\src','c:/demo/atlas'))
        self.assertFalse(support.in_project(r'C:\Demo\Atlas2',r'C:\Demo\Atlas'))
        self.assertTrue(support.in_project(r'\\host\share\app',r'\\host\share'))
        self.assertTrue(support.in_project('/demo/work/app','/demo/work'))
        self.assertFalse(support.in_project('/demo/Work','/demo/work'))
        self.assertEqual(support.project_name('C:/Demo/Atlas/'),'Atlas')
        self.assertEqual(server.find_root('D:/Demo/Atlas'),r'D:\Demo\Atlas')

    def test_profile_paths(self):
        with tempfile.TemporaryDirectory() as root:
            profile = Path(root)/'Claude'
            (profile/'claude-code-sessions').mkdir(parents=True)
            with patch.object(metrics,'profile_roots',return_value=[Path(root)]):
                self.assertEqual(metrics.profiles(), [profile])

    def test_live_process(self):
        self.assertTrue(support.process_alive(os.getpid()))
        self.assertFalse(support.process_alive(0))

    def test_lock(self):
        with tempfile.TemporaryDirectory() as root:
            marker = Path(root)/'.board-running'
            marker.write_text(str(os.getpid()))     # left by a crash, naming a live process
            held = support.hold(marker)
            self.assertTrue(held)
            code = 'import sys,platform_support as s; sys.exit(s.hold(sys.argv[1]) is None)'
            other = [sys.executable,'-c',code,str(marker)]
            self.assertEqual(subprocess.run(other).returncode, 1)
            held.close()
            self.assertEqual(subprocess.run(other).returncode, 0)

    def test_second_board_is_refused(self):
        first = server.BoardServer(('127.0.0.1',0), server.Handler)
        try:
            with self.assertRaises(OSError):
                server.BoardServer(first.server_address, server.Handler).server_close()
        finally:
            first.server_close()

    def test_usage(self):
        now = 1798650000000     # Dec 30 2026, 17:00 UTC
        text = ('Current session: 12% used · resets 6pm (America/New_York)\n'
                'Current week (all models): 40.5% used · resets Jan 5, 2027 at 8pm (America/New_York)\n')
        windows = usage.parse(text, now)
        self.assertEqual((windows['5 hours']['used'], windows['Weekly']['used']), (12, 40.5))
        with patch.object(usage,'ZoneInfo',side_effect=usage.ZoneInfoNotFoundError):
            local = usage.parse(text, now)          # Windows without the tzdata package
        for label in ('5 hours','Weekly'):
            self.assertGreater(local[label]['reset'], now)

    def test_usage_command(self):
        done = subprocess.CompletedProcess([], 0, stdout=b'{"orgId":"demo"}')
        with patch.object(usage.subprocess,'run',return_value=done) as run, \
             patch.object(usage,'executable',return_value='claude'):
            self.assertEqual(usage.run(usage.MAIN,'auth','status'), {'orgId':'demo'})
        self.assertEqual(run.call_args.kwargs['creationflags'], 0x08000000 if os.name=='nt' else 0)

    def test_same_account_in_two_folders(self):
        with tempfile.TemporaryDirectory() as root:
            for folder, at in [('Packaged',2000),('Standard',1000)]:
                profile = Path(root)/folder/'Claude'
                (profile/'claude-code-sessions').mkdir(parents=True)
                (profile/'config.json').write_text(json.dumps(dict(lastKnownAccountUuid='user')))
                (profile/'plan-usage-history.json').write_text(json.dumps(dict(
                    samples=[dict(t=at,org='org',u=dict(fh=at/100))])))
            roots = [Path(root)/'Packaged', Path(root)/'Standard']
            with patch.object(metrics,'profile_roots',return_value=roots), \
                 patch.object(metrics,'CLI',Path(root)/'none'),patch.object(providers,'HOME',Path(root)/'none'):
                found = metrics.accounts([dict(account='claude-user',org='org')], [])
            self.assertEqual([a['at'] for a in found], [2000])

    def test_shell_agents(self):
        for output, name, command in [
                ('/private/tmp/claude-501/demo/tasks/b1.output','Bash','codex exec "Review"'),
                (r'C:\Users\Demo User\AppData\Local\Temp\claude\C--Demo\id\tasks\b1.output','PowerShell','claude.exe -p "Review"')]:
            chat = transcripts.ChatFile('unused')
            chat.tool_use(dict(id='t1',name=name,input=dict(command=command,run_in_background=True)), 1)
            chat.tool_result(dict(tool_use_id='t1',content='Output is being written to: '+output+'. Wait.'), 2, None)
            self.assertEqual(chat.cli['t1']['outputFile'], output)

    def test_sources(self):
        with tempfile.TemporaryDirectory() as root:
            base=Path(root)
            desktop=base/'Claude'/'claude-code-sessions'/'user'/'org'
            desktop.mkdir(parents=True)
            record=dict(sessionId='local_example',cwd=r'C:\Example\Café',title='Example',createdAt=1,
                        lastActivityAt=2,lastFocusedAt=3)
            (desktop/'local_example.json').write_text(json.dumps(record,ensure_ascii=False),encoding='utf-8')
            (base/'sessions').mkdir()
            log=base/'sessions'/'test.jsonl'
            log.write_text(json.dumps(dict(type='event_msg',payload=dict(type='task_complete',
                           last_agent_message='Demo reply')))+'\n',encoding='utf-8')
            db=sqlite3.connect(base/'state_5.sqlite')
            db.execute('CREATE TABLE threads(id,cwd,title,created_at,updated_at,rollout_path,archived,source)')
            db.execute('INSERT INTO threads VALUES(?,?,?,?,?,?,?,?)',
                       ('demo','c:/EXAMPLE/Café','Test',1,int(time.time()),str(log),0,'desktop'))
            db.commit()
            db.close()
            with patch.object(metrics,'profile_roots',return_value=[base]), \
                 patch.object(providers,'HOME',base),patch.object(transcripts,'CLAUDE',str(base)), \
                 patch.object(transcripts,'PROJECTS',str(base/'projects')),patch.object(server,'STATE_DIR',str(base/'state')), \
                 patch.object(metrics,'CLI',base/'none'):
                b=server.build('C:/example/café')
                self.assertEqual(len(b['projects']),1)
                self.assertEqual({c['provider'] for c in b['chats']},{'Claude','Codex'})
                self.assertEqual(providers.preview('codex-demo')['reply'],'Demo reply')

    def test_hook(self):
        with tempfile.TemporaryDirectory() as root:
            hook=Path(root)/'hook.py'
            shutil.copy('hook.py',hook)
            for event in ['SessionStart','UserPromptSubmit']:
                data=dict(session_id='example',cwd=root,hook_event_name=event,prompt='Hello')
                subprocess.run([sys.executable,str(hook)],input=json.dumps(data).encode(),check=True)
            data=json.loads((hook.parent/'state/example.json').read_bytes())
            self.assertEqual(data['status'],'working')

    @unittest.skipUnless(os.name=='nt','Windows only')
    def test_app_link(self):
        import routing
        sid='local_00000000-0000-0000-0000-000000000000'
        with patch.object(metrics,'records',return_value=[dict(sessionId=sid)]), patch('os.startfile') as launch:
            self.assertTrue(routing.open_chat('unrecognized'))
            launch.assert_not_called()
            self.assertEqual(routing.open_chat(sid),'')
            launch.assert_called_once_with('claude://claude.ai/epitaxy/'+sid)

    @unittest.skipUnless(os.name=='nt','Windows only')
    def test_windows_install(self):
        with tempfile.TemporaryDirectory(prefix='board test ') as root:
            base=Path(root)
            env=dict(os.environ,APPDATA=str(base/'Roaming'),LOCALAPPDATA=str(base/'Local'),
                     CLAUDE_CONFIG_DIR=str(base/'Claude config'),CODEX_HOME=str(base/'Codex'))
            app=base/'Claude config/session-board'
            shortcut=base/'Roaming/Microsoft/Windows/Start Menu/Programs/Startup/Session Board.lnk'
            record_dir=base/'Local/Packages/Claude_demo/LocalCache/Roaming/Claude/claude-code-sessions/user/org'
            record_dir.mkdir(parents=True)
            (record_dir/'local_demo.json').write_text(json.dumps(dict(sessionId='local_demo',cwd=r'C:\Example\Board')))
            def run(*args):
                subprocess.run([sys.executable,'install.py',*args],env=env,check=True,timeout=30)
            def check():
                with urlopen('http://127.0.0.1:47615/status.json?project=all',timeout=5) as response:
                    self.assertEqual(json.load(response)['chats'][0]['id'],'local_demo')
            try:
                run()
                self.assertTrue(shortcut.is_file())
                check()
                run()                   # an update replaces the running copy
                check()
                run('--no-startup')
                self.assertFalse(shortcut.exists())
                check()
            finally:
                if (app/'.session-board-install').exists():
                    run('--uninstall')
            self.assertFalse((app/'server.py').exists())
            self.assertFalse(shortcut.exists())
            self.assertTrue((record_dir/'local_demo.json').exists())


if __name__=='__main__':
    unittest.main()
