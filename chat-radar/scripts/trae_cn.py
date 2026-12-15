"""Read Trae CN local session summaries and file names only. No network."""
import json, re, subprocess
from pathlib import Path

HOME = Path.home()
MEM = HOME/'.trae-cn/memory/projects'
SNAP = HOME/'Library/Application Support/Trae CN/ModularData/ai-agent/snapshot'
ID = re.compile('[0-9a-f]{24}')


def clip(t):
    return re.sub(r'(?i)(?:bearer\s+|sk-|(?:token|password|api[_-]?key)\s*[:=]\s*)\S+', '[redacted]', str(t))[:160]


def collect(exclude=None):
    sessions, warnings = {}, []
    for f in sorted(MEM.glob('*/*/session_memory_*.jsonl')):
        sid = f.stem[len('session_memory_'):]
        if not ID.fullmatch(sid) or sid == exclude or MEM not in f.resolve().parents:
            continue
        try:
            with f.open() as stream:
                for line in stream:
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        warnings.append('invalid line '+sid)
                        continue
                    if not isinstance(msg,dict) or not msg.get('intent'):
                        continue
                    r = sessions.setdefault(sid, {})
                    r['summary_count'] = r.get('summary_count',0)+1
                    ts = str(msg.get('message_summary_time') or '')
                    if ts >= r.get('summary_time',''):
                        r.update(summary_time=ts,project_key=f.parents[1].name.split('--p2-')[0],
                                 intent=clip(msg['intent']),outcome=clip(msg.get('outcome','')))
        except OSError:
            warnings.append('memory inaccessible '+sid)
    for d in sorted(SNAP.glob('*/v2')):
        sid = d.parent.name
        if not ID.fullmatch(sid) or sid == exclude or SNAP not in (d/'.git').resolve().parents:
            continue
        try:
            log = subprocess.check_output(['/usr/bin/git','--no-pager','--no-optional-locks','-C',str(d),
                    '-c','core.quotePath=false','log','--all','--no-ext-diff','--no-textconv','--no-renames',
                    '--format=@%ci','--name-only','--','base/content/'],timeout=12,stderr=subprocess.DEVNULL,
                    env={'PATH':'/usr/bin:/bin','GIT_ALLOW_PROTOCOL':'','GIT_NO_LAZY_FETCH':'1'}).decode(errors='replace').splitlines()
        except (OSError,subprocess.SubprocessError):
            warnings.append('snapshot unavailable '+sid)
            continue
        files = list(dict.fromkeys(l[13:] for l in log if l.startswith('base/content/') and
                                  not re.search(r'(?i)\.env|secret|credential|password|token|\.pem|\.key$',l)))
        r = sessions.setdefault(sid,{})
        if files:
            r.update(snapshot_time=log[0][1:],file_count=len(files),files=files[:10])
    rows = [dict(id=k,**v) for k,v in sessions.items() if v]
    rows.sort(key=lambda x:max(x.get('summary_time',''),x.get('snapshot_time','')),reverse=True)
    return dict(summaries=sum('intent' in x for x in rows),files_only=sum('intent' not in x for x in rows),
                no_evidence=len(sessions)-len(rows),warnings=warnings,items=rows)
