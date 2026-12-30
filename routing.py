"""Open a chat in Claude: the matching running profile on macOS, the default app on Windows."""
import os
import re
import subprocess

import metrics

# The default URL handler cannot distinguish two copies of the same bundle.
SEND = """
ObjC.import('AppKit');
function run(args){
    const pid=Number(args[0]);
    const app=$.NSRunningApplication.runningApplicationWithProcessIdentifier(pid);
    if(ObjC.unwrap(app.bundleIdentifier)!=='com.anthropic.claudefordesktop')
        throw Error('Claude is no longer running');
    const D=$.NSAppleEventDescriptor;
    const target=D.descriptorWithProcessIdentifier(pid);
    const event=D.appleEventWithEventClassEventIDTargetDescriptorReturnIDTransactionID(
        0x4755524c,0x4755524c,target,-1,0);
    event.setParamDescriptorForKeyword(D.descriptorWithString(args[1]),0x2d2d2d2d);
    const err=Ref();
    event.sendEventWithOptionsTimeoutError(1,3,err);
    if(err[0] && !err[0].isNil())throw Error(ObjC.unwrap(err[0].localizedDescription));
    app.activateWithOptions(2);
}
"""


def running_profile(folder):
    processes = subprocess.check_output(['/bin/ps','-axww','-o','pid=,command='],text=True,errors='replace',timeout=3)
    for line in processes.splitlines():
        match = re.match(r'^\s*(\d+)\s+/(?:Applications|Users/[^/]+/Applications)/Claude\.app/Contents/MacOS/Claude(?: (.*))?$',line)
        if not match:
            continue
        args = match[2] or ''
        if ('--user-data-dir='+str(folder)) in args:
            suffix = args.partition('--user-data-dir='+str(folder))[2]
            if not suffix or suffix.startswith(' --'):
                return match[1]
        elif folder.name=='Claude' and '--user-data-dir' not in args:
            return match[1]


def destination(sid):
    if not re.fullmatch(r'local_[a-f0-9-]{36}',sid):
        return
    for folder in metrics.profiles():
        user = metrics.document(folder/'config.json').get('lastKnownAccountUuid')
        if not user or not re.fullmatch(r'[a-f0-9-]{36}',user):
            continue
        for path in (file for profile in metrics.profiles() for file in
                     (profile/'claude-code-sessions'/user).glob('*/'+sid+'.json')):
            record=metrics.document(path)
            if record.get('sessionId')==sid and not record.get('isArchived'):
                return folder


def open_chat(sid):
    if os.name == 'nt':
        if not re.fullmatch(r'local_[a-f0-9-]{36}',sid) or not any(
                r['sessionId']==sid and not r.get('isArchived') for r in metrics.records()):
            return 'Session unavailable'
        try:
            os.startfile('claude://claude.ai/epitaxy/'+sid)
        except OSError:
            return 'Windows could not open the Claude app link. Check the default app for claude://.'
        return ''
    folder=destination(sid)
    if not folder:
        return 'Profile unavailable'
    pid=running_profile(folder)
    if not pid:
        return 'Start this Claude profile, then try again.'
    subprocess.run(['/usr/bin/osascript','-l','JavaScript','-e',SEND,pid,
                    'claude://claude.ai/epitaxy/'+sid],check=True,timeout=6,capture_output=True)
    return ''
