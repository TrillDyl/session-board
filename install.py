"""Install or remove the local login service and Claude skill."""
import argparse
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get('CLAUDE_CONFIG_DIR','~/.claude')).expanduser().resolve()
APP = ROOT/'session-board'
SKILL = ROOT/'skills/session-board/SKILL.md'
AGENTS = Path.home()/'Library/LaunchAgents'
LABEL = 'local.session-board'
PLIST = AGENTS/(LABEL+'.plist')
WINDOWS = os.name == 'nt'
if WINDOWS:
    import windows_service
    PLIST = windows_service.shortcut()
else:
    DOMAIN = 'gui/'+str(os.getuid())
FILES = ['platform_support.py','server.py','transcripts.py','providers.py','metrics.py','routing.py','usage.py','hook.py','index.html']
if WINDOWS:
    FILES.append('windows_service.py')
MARK = APP/'.session-board-install'


def service(command):
    subprocess.run(['launchctl',command,DOMAIN,str(PLIST)],check=command=='bootstrap')


def install(start_at_login=True):
    if not MARK.exists() and (PLIST.exists() or SKILL.exists() or any((APP/f).exists() for f in FILES)):
        sys.exit('An existing installation was found. Back it up and migrate it separately.')
    if WINDOWS and MARK.exists():
        windows_service.stop(APP)
    elif not WINDOWS and PLIST.exists():
        service('bootout')
    APP.mkdir(parents=True,exist_ok=True,mode=0o700)
    SKILL.parent.mkdir(parents=True,exist_ok=True)
    if not WINDOWS:
        AGENTS.mkdir(parents=True,exist_ok=True)
    MARK.touch()
    for name in FILES:
        shutil.copy2(HERE/name,APP/name)
    shutil.copy2(HERE/'SKILL.md',SKILL)
    if WINDOWS:
        windows_service.configure(APP, start_at_login)
        windows_service.start(APP)
        print('Open http://127.0.0.1:47615/?project=all')
        return
    with PLIST.open('wb') as out:
        plistlib.dump(dict(Label=LABEL,ProgramArguments=[sys.executable,str(APP/'server.py'),'--root','/'],
            EnvironmentVariables={k:os.environ[k] for k in ('CLAUDE_CONFIG_DIR','CODEX_HOME') if k in os.environ},
            RunAtLoad=True,KeepAlive=True,StandardErrorPath=str(APP/'server.log')),out)
    service('bootstrap')
    print('Open http://127.0.0.1:47615/?project=all')


def uninstall():
    if not MARK.exists():
        sys.exit('This installer does not own the current installation.')
    if WINDOWS:
        windows_service.stop(APP)
        for target in (PLIST, APP/'windows.local.json', APP/'.board-stop', APP/'.board-running'):
            target.unlink(missing_ok=True)
    elif PLIST.exists():
        service('bootout')
        PLIST.unlink()
    for target in [APP/f for f in FILES]+[SKILL,MARK]:
        target.unlink(missing_ok=True)
    print('Removed Session Board. Logs, local state and source transcripts were retained.')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--uninstall',action='store_true')
    if WINDOWS:
        parser.add_argument('--no-startup', action='store_true', help='Skip automatic startup at sign-in')
    args=parser.parse_args()
    if args.uninstall:
        uninstall()
    else:
        install(start_at_login=not getattr(args, 'no_startup', False))
