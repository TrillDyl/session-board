"""Local app profiles, recorded subscription windows and transcript counters."""
import json
import os
from functools import lru_cache
from pathlib import Path
import providers
import transcripts
import usage
from platform_support import profile_roots

# Claude Code's own settings, which name the account it is signed in to.
CLI = (Path(os.environ['CLAUDE_CONFIG_DIR']).expanduser() if os.environ.get('CLAUDE_CONFIG_DIR') else Path.home())/'.claude.json'
PARSED = {}     # path -> (its stamp, its contents), so an unchanged file is read once
MAIN_NAME = 'Main'      # the standard Claude profile, when there are others


def document(path):
    try:
        info = path.stat()
        stamp = info.st_mtime_ns, info.st_size, info.st_ino
        known = PARSED.get(path)
        if known and known[0] == stamp:
            return known[1]
        data = json.loads(path.read_bytes())
        data = data if isinstance(data, dict) else {}
        PARSED[path] = stamp, data
        return data
    except (ValueError, OSError):
        PARSED.pop(path, None)
        return {}


def profiles():
    return sorted(p for root in profile_roots() for p in root.glob('Claude*') if (p/'claude-code-sessions').is_dir())


def records():
    found = {}
    for profile in profiles():
        for path in (profile/'claude-code-sessions').glob('*/*/local_*.json'):
            r = document(path)
            if r.get('cwd') and r.get('sessionId'):
                r['account'] = 'claude-' + path.parent.parent.name
                r['org'] = path.parent.name
                key = r['sessionId']
                if (r.get('lastActivityAt') or 0) >= (found.get(key,{}).get('lastActivityAt') or 0):
                    found[key] = r
    return list(found.values())


def cli_account():
    """The account Claude Code itself is signed in to, or {}."""
    found = document(CLI).get('oauthAccount')
    if not isinstance(found,dict) or not found.get('accountUuid') or usage.SIGNED_IN.get(usage.MAIN) == '':
        return {}
    return dict(id='claude-'+found['accountUuid'], org=found.get('organizationUuid'), email=found.get('emailAddress'))


def live_usage(orgs):
    return max((usage.LATEST[o] for o in orgs if o in usage.LATEST), key=lambda r:r['at'], default={})


def claude_usage(profile, orgs):
    saved, live = saved_usage(profile, orgs), live_usage(orgs)
    return live if live.get('at',0) > saved.get('at',0) else saved


def sign_in(profile, orgs, email):
    """The command that gives this profile live usage, if none of the sign-ins cover it."""
    held = dict(usage.SIGNED_IN)
    if not orgs or usage.MAIN not in held or orgs & {held[n] for n in usage.logins() if n in held}:
        return {}
    return dict(connect=usage.sign_in_command(profile.name, email), wrongLogin=bool(held.get(profile.name)))


def saved_usage(profile, orgs):
    samples = document(profile/'plan-usage-history.json').get('samples') or []
    sample = max((s for s in samples if isinstance(s,dict) and s.get('org') in orgs
                  and isinstance(s.get('t'),int) and isinstance(s.get('u'),dict)),
                 key=lambda s:s['t'],default=None)
    if not sample:
        return {}
    windows = {}
    for key, label in [('fh','5 hours'),('sd','Weekly')]:
        value = sample['u'].get(key)
        if isinstance(value,(int,float)):
            windows[label] = {'used':value}
    return dict(at=sample['t'], windows=windows)


@lru_cache(maxsize=128)
def codex_metrics(path, stamp):
    quota, tokens = {}, {}
    try:
        for row in providers.tail(path, 2097152):
            p = row.get('payload')
            if not isinstance(p,dict) or p.get('type')!='token_count':
                continue
            usage = (p.get('info') or {}).get('total_token_usage')
            if usage:
                tokens = {k:usage[k] for k in ('input_tokens','output_tokens','cached_input_tokens',
                          'reasoning_output_tokens','total_tokens') if isinstance(usage.get(k),int)}
            limits = p.get('rate_limits') or {}
            if limits.get('limit_id') not in (None,'codex'):
                continue
            windows = {}
            for key in ('primary','secondary'):
                w = limits.get(key) or {}
                duration = w.get('window_minutes')
                if not isinstance(w.get('used_percent'),(float,int)) or not duration:
                    continue
                label = {300:'5 hours',10080:'Weekly'}.get(duration,str(duration)+' min')
                windows[label] = dict(used=w['used_percent'], reset=(w.get('resets_at') or 0)*1000)
            if windows:
                quota = dict(at=transcripts.ms(row.get('timestamp','')),windows=windows)
    except (OSError,ValueError,TypeError,AttributeError):
        pass
    return quota,tokens


def terminal_account(items):
    """Whose terminal chats these are: Claude Code's account, else the only Claude one. None if unclear."""
    claude = [a['id'] for a in items if a['app']=='Claude']
    mine = cli_account().get('id')
    return mine if mine in claude else claude[0] if len(claude)==1 else None


def accounts(recs, extra, terminal=False):
    """Every account in use here, Claude ones first. terminal: there are chats the Claude app has no record of."""
    items, orgs = {}, {}
    aliases = document(Path(__file__).with_name('accounts.local.json'))
    for r in recs:
        orgs.setdefault(r['account'],set()).add(r['org'])
    cli = cli_account()
    if cli and not orgs.get(cli['id']):
        orgs[cli['id']] = {cli['org']}
    for profile in profiles():
        uid = document(profile/'config.json').get('lastKnownAccountUuid')
        if not uid:
            continue
        key = 'claude-'+uid
        name = profile.name.removeprefix('Claude').strip('- ') or MAIN_NAME
        mine = orgs.get(key,set())
        item = dict(id=key,name=name,app='Claude',**claude_usage(profile,mine),
                    **sign_in(profile,mine,aliases.get(key,'')))
        # Windows can hold a standard and a packaged copy of one account: keep the newer sample.
        if key not in items or items[key].get('at',0) <= item.get('at',0):
            items[key] = item
    for key in orgs:
        if key not in items:
            name = 'Claude Code' if key == cli.get('id') else 'Profile '+key[7:13]
            items[key] = dict(id=key,name=name,app='Claude',**live_usage(orgs[key]))
    if not items and (terminal or usage.SIGNED_IN.get(usage.MAIN)):
        # Claude Code with an API key, or a version that does not name its account.
        items['Claude'] = dict(id='Claude',name='Claude',app='Claude',**live_usage({usage.SIGNED_IN.get(usage.MAIN)}))
    if len(items) == 1:         # nothing to tell it apart from
        only = next(iter(items.values()))
        if only['name'] in (MAIN_NAME,'Claude Code') or only['name'].startswith('Profile '):
            only['name'] = 'Claude'
    if not usage.executable():
        for item in items.values():
            item['noCli'] = True
    if cli.get('email'):
        items[cli['id']]['email'] = cli['email']
    for key,item in items.items():
        if key in aliases:
            item['email'] = aliases[key]
    quota = {}
    for c in extra[:12]:
        source = providers.SOURCES.get(c['id'])
        if source:
            try:
                data,_ = codex_metrics(source[1],Path(source[1]).stat().st_mtime_ns)
                if data.get('at',0)>quota.get('at',0):
                    quota=data
            except OSError:
                continue
    # The folder alone can be left over from another tool, so look for a chat or a sign-in.
    if extra or (providers.HOME/'auth.json').is_file():
        items['Codex'] = dict(id='Codex',name='Codex',app='Codex',**quota)
    return list(items.values())


def session_tokens(sid):
    provider,path = providers.SOURCES.get(sid,('',None))
    if not path:
        return {}
    try:
        if provider=='Codex':
            return codex_metrics(path,Path(path).stat().st_mtime_ns)[1]
        return transcripts.tail(transcripts.ChatFile,path).usage
    except OSError:
        return {}
