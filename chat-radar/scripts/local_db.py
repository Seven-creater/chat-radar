"""Read-only macOS session previews. No history is written to the workspace."""
import datetime
import json
import re
import sqlite3
from pathlib import Path

HOME = Path.home()


def preview(t):
    t = re.sub(r'(?i)\b(?:bearer\s+|sk-|(?:api[_-]?key|password|token)\s*[:=]\s*)[^\s,]+', '[已遮盖]', t)
    return t[:360] + ('…' if len(t) > 360 else '')


def workbuddy(db, row, result):
    sid, cwd = row[:2]
    if not re.fullmatch('[a-fA-F0-9-]+', sid):
        raise ValueError('unknown session ID')
    path = HOME / '.workbuddy/projects' / cwd.strip('/').replace('/', '-') / (sid+'.jsonl')
    with path.open() as stream:
        for line in stream:
            try:
                x = json.loads(line)
            except json.JSONDecodeError:
                result['warning'] = '有不完整记录'
                continue
            if x.get('cwd') != cwd or x.get('sessionId', sid) != sid:
                continue
            kind = x.get('type')
            if kind not in ('message','function_call','function_call_result','acp-terminal-state'):
                continue
            result['event_ms'] = x.get('timestamp')
            result['event'] = x.get('stopReason') or x.get('name') or kind
            if kind != 'message':
                continue
            for item in x.get('content', []):
                if not isinstance(item, dict):
                    continue
                text = item.get('text','')
                if x.get('role') == 'user':
                    q = re.fullmatch(r'\s*<user_query>(.*?)</user_query>\s*',text,re.S)
                    if q:
                        result['user'] = preview(q[1])
                        result.pop('assistant',None)
                elif x.get('role') == 'assistant' and item.get('type') == 'output_text':
                    result['assistant'] = preview(text)


def zcode(db, row, result):
    sql = """select m.time_created,json_extract(m.data,'$.role'),json_extract(p.data,'$.text')
        from message m join part p on p.message_id=m.id and p.session_id=m.session_id
        where m.session_id=? and json_extract(p.data,'$.type')='text'
        and json_extract(m.data,'$.metadata.source') is null
        and coalesce(json_extract(m.data,'$.metadata.visibility'),'')!='model-only'
        and not coalesce(json_extract(p.data,'$.synthetic'),0)
        order by m.sequence desc,p.sequence desc"""
    for ts, role, text in db.execute(sql,(row[0],)):
        if role not in ('user','assistant') or not text:
            continue
        result.setdefault('event_ms',ts)
        result.setdefault(role,preview(text))
        if role == 'user':
            break


SOURCES = {
    'workbuddy': ('.workbuddy/workbuddy.db',
        'select id,cwd,coalesce(custom_title,title),status from sessions where deleted_at is null', workbuddy),
    'zcode': ('.zcode/cli/db/db.sqlite',
        '''select id,directory,title,last_outcome from session where time_archived is null
        and time_deleted is null and parent_id is null''', zcode)
}


def collect(source, project=None, exclude=None, only=None, index=False):
    path, sql, read = SOURCES[source]
    file = HOME/path
    db = sqlite3.connect(file.as_uri()+'?mode=ro',uri=True,timeout=2)
    frozen = None

    def stable_stamp():
        if any(Path(str(file)+suffix).exists() for suffix in ('-wal','-shm','-journal')):
            return None
        st = file.stat()
        return st.st_ino, st.st_size, st.st_mtime_ns

    out = []
    try:
        try:
            db.execute('SELECT count(*) FROM sqlite_master').fetchone()
        except sqlite3.OperationalError as exc:
            # Closed WAL databases may lack sidecars on macOS. Never ignore a live WAL.
            frozen = stable_stamp()
            if frozen is None or 'unable to open database file' not in str(exc):
                raise
            db.close()
            db = sqlite3.connect(file.as_uri()+'?mode=ro&immutable=1',uri=True,timeout=2)
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        for row in db.execute(sql):
            sid, cwd, title, state = row
            if sid == exclude or (only and sid != only) or (project and cwd != project):
                continue
            r = dict(id=sid, project=cwd, title=preview(title or ''), recorded_state=state)
            if not index:
                try:
                    read(db,row,r)
                    if not r.get('user'):
                        r.setdefault('warning','未定位到用户原话')
                except (OSError,ValueError,TypeError,sqlite3.Error) as err:
                    r['warning'] = type(err).__name__
            out.append(r)
    finally:
        db.close()
    if frozen is not None and stable_stamp() != frozen:
        raise sqlite3.OperationalError('读取期间数据库状态改变，请重新查询')
    out.sort(key=lambda r:r.get('event_ms') or 0, reverse=True)
    for r in out:
        ts = r.pop('event_ms',None)
        if ts:
            r['last_visible_time'] = datetime.datetime.fromtimestamp(ts/1000).astimezone().isoformat(timespec='seconds')
    return out
