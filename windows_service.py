"""Current-user Windows startup and lifecycle helpers."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from platform_support import hold


def shortcut():
    return (Path(os.environ['APPDATA'])/'Microsoft/Windows/Start Menu/Programs'
            /'Startup'/'Session Board.lnk')


def running(app):
    marker = app/'.board-running'
    if not marker.exists():
        return False
    held = hold(marker)
    if held:
        held.close()
    return not held


def stop(app):
    marker = app/'.board-stop'
    marker.touch()
    for _ in range(50):
        if not running(app):
            (app/'.board-running').unlink(missing_ok=True)
            return
        time.sleep(.1)
    sys.exit('Session Board is still running. Close it and retry.')


def start(app):
    if running(app):
        return
    (app/'.board-stop').unlink(missing_ok=True)
    args = [sys.executable, str(app/'windows_service.py')]
    with (app/'server.log').open('ab') as log:
        child = subprocess.Popen(args, cwd=app, stdin=subprocess.DEVNULL,
                                 stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
    for _ in range(100):
        if child.poll() is not None:
            break
        if running(app):
            return
        time.sleep(.1)
    sys.exit(f'Could not start Session Board. Check port 47615 and {app / "server.log"}.')


def configure(app, login):
    config = {k:os.environ[k] for k in ('CODEX_HOME','CLAUDE_CONFIG_DIR') if k in os.environ}
    (app/'windows.local.json').write_text(json.dumps(config),encoding='utf-8')
    link = shortcut()
    if not login:
        link.unlink(missing_ok=True)
        return
    link.parent.mkdir(parents=True,exist_ok=True)
    python = Path(sys.executable).with_name('pythonw.exe')
    if not python.exists():
        python = Path(sys.executable)
    env = dict(os.environ, SB_LINK=str(link), SB_PYTHON=str(python), SB_DIR=str(app),
               SB_ARGUMENTS=subprocess.list2cmdline([str(app/'windows_service.py')]))
    script = """
    $ErrorActionPreference = 'Stop'
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SB_LINK)
    $link.TargetPath = $env:SB_PYTHON
    $link.Arguments = $env:SB_ARGUMENTS
    $link.WorkingDirectory = $env:SB_DIR
    $link.Description = 'Start the local Session Board at sign-in'
    $link.Save()
    """
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
                   env=env,check=True)


if __name__ == '__main__':
    app = Path(__file__).resolve().parent
    if not (app/'.session-board-install').exists():
        sys.exit('Use install.py or run server.py --root / directly.')
    if not running(app):
        (app/'.board-stop').unlink(missing_ok=True)
        config = json.loads((app/'windows.local.json').read_text(encoding='utf-8'))
        for name in ('CODEX_HOME','CLAUDE_CONFIG_DIR'):
            if name in config:
                os.environ[name] = config[name]
        sys.stdout = sys.stderr = (app/'server.log').open('a',encoding='utf-8')
        import server
        sys.argv = [str(app/'server.py'),'--root','/','--managed']
        server.main()
