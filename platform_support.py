"""Platform differences for local session discovery."""
import ntpath
import os
import re
import shlex
from pathlib import Path


def project_path(value):
    if not value or value == '/':
        return value
    if ntpath.splitdrive(value)[0] or value.startswith('\\\\'):
        path = ntpath.normpath(value)
        prefix = '\\\\?\\'
        if path.startswith(prefix + 'UNC\\'):
            path = '\\\\' + path[8:]
        elif path.startswith(prefix):
            path = path[4:]
        return ntpath.normcase(path)
    return value.rstrip('/') or '/'


def project_name(value):
    if not value or value == '/':
        return ''
    if ntpath.splitdrive(value)[0]:
        return ntpath.basename(ntpath.normpath(value)) or ntpath.splitdrive(value)[0]
    return value.rstrip('/').rsplit('/',1)[-1]


def in_project(cwd, root):
    if not cwd or not root:
        return False
    if root == '/':
        return True
    path, base = project_path(cwd), project_path(root)
    sep = '\\' if ntpath.splitdrive(base)[0] else '/'
    return path == base or path.startswith(base.rstrip(sep) + sep)


def profile_roots():
    if os.name != 'nt':
        return [Path.home()/'Library/Application Support']
    roaming = Path(os.environ.get('APPDATA', Path.home()/'AppData/Roaming'))
    local = Path(os.environ.get('LOCALAPPDATA', Path.home()/'AppData/Local'))
    return [roaming, *(local/'Packages').glob('Claude*/LocalCache/Roaming')]


def with_env(name, value, command, windows=os.name == 'nt'):
    """A line to paste in Terminal or PowerShell that runs command with one variable set."""
    if not windows:
        return name + '=' + shlex.quote(value) + ' ' + ' '.join(map(shlex.quote, command))
    def quote(text):        # PowerShell also ends a string at a curly quote
        return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r'\1\1', text) + "'"
    line = ' '.join(c if re.fullmatch(r'[A-Za-z][\w-]*|--[a-z-]+', c) else quote(c) for c in command)
    # PowerShell has no one-command variable, so put the old value back afterwards.
    return '$old=$env:%s; $env:%s=%s; %s; $env:%s=$old' % (name, name, quote(value), line, name)


def hold(path):
    """Open and lock path, or return None while another process has it.

    The system drops the lock when its owner exits, even after a crash or a
    restart, so unlike a saved process id it can't point at the wrong process.
    """
    f = open(path, 'a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def process_alive(pid):
    if pid <= 0:
        return False
    if os.name != 'nt':
        os.kill(pid, 0)
        return True
    # os.kill(pid, 0) can terminate a Windows process. Only query its state.
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return ctypes.get_last_error() == 5  # ACCESS_DENIED: running, but not ours to query
    try:
        return kernel.WaitForSingleObject(handle, 0) == 258  # WAIT_TIMEOUT
    finally:
        kernel.CloseHandle(handle)
