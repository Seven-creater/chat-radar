"""Read the latest visible turn from each top-level Claude Code transcript."""
import json
import os
import re
from pathlib import Path
from local_db import preview

UUID = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')
INTERNAL = ('<local-command-', '<command-', '<system-reminder>', '<task-notification>',
            '<teammate-message', '<bash-stdout>', '<bash-stderr>', '<ide_opened_file>')


def reverse_lines(stream, chunk=65536):
    pos = stream.seek(0, 2)
    suffix = b''
    while pos:
        size = min(pos, chunk)
        pos -= size
        stream.seek(pos)
        parts = stream.read(size).split(b'\n')
        if len(parts) == 1:
            suffix = parts[0] + suffix
            continue
        yield parts.pop() + suffix
        yield from reversed(parts[1:])
        suffix = parts[0]
    yield suffix


def safe_preview(text):
    text = re.sub(r'(?im)^.*(?:\bssh\s|\.ssh/|PRIVATE KEY|Authorization:|password\s*[:=]|密码[：:]).*$', '[敏感行已省略]', text)
    text = re.sub(r'\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b', '[地址已省略]', text)
    return preview(text)


def text_blocks(content):
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ''
    return ' '.join(b['text'] for b in content if isinstance(b, dict)
                    and b.get('type') == 'text' and isinstance(b.get('text'), str)).strip()


def latest(file, project=None, index=False):
    row = {'id': file.stem}
    with file.open('rb') as stream:
        for line in reverse_lines(stream):
            if not line.strip():
                continue
            try:
                x = json.loads(line)
            except (ValueError, UnicodeError):
                row['warning'] = '有不完整记录'
                continue
            if not isinstance(x, dict) or x.get('sessionId') != file.stem or x.get('isSidechain') or x.get('isMeta'):
                continue
            kind = x.get('type')
            if kind not in ('assistant','user') or not isinstance(x.get('message'),dict):
                continue
            if project and x.get('cwd') != project:
                return None
            if x.get('isApiErrorMessage'):
                row['warning'] = '有调用错误，结果待核实'
                continue
            text = text_blocks(x['message'].get('content'))
            if kind == 'user' and text.startswith('[Request interrupted by user'):
                if 'last_visible_time' not in row:
                    row.setdefault('event','interrupted')
                    row.setdefault('last_visible_time',x.get('timestamp') or '')
                continue
            if not text or text.startswith(INTERNAL):
                continue
            row.setdefault('project', x.get('cwd'))
            row.setdefault('last_visible_time', x.get('timestamp') or '')
            if not index:
                row.setdefault(kind,safe_preview(text))
            if kind == 'user':
                return row
    return None


def collect(args):
    root = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home()/'.claude')/'projects'
    if not root.is_dir():
        raise ValueError('找不到 Claude Code 本地 projects 目录')
    exclude = {args.exclude,os.environ.get('CLAUDE_CODE_SESSION_ID'),os.environ.get('CLAUDE_SESSION_ID')}
    rows, failed, skipped = [], 0, 0
    for f in root.glob('*/*.jsonl'):
        if (not UUID.fullmatch(f.stem) or f.stem in exclude or (args.only and args.only != f.stem)
                or f.is_symlink() or f.parent.is_symlink()):
            continue
        try:
            row = latest(f,args.project,args.index)
        except OSError:
            failed += 1
            continue
        if row:
            rows.append(row)
        else:
            skipped += 1
    rows.sort(key=lambda r:r['last_visible_time'], reverse=True)
    return dict(count=len(rows),failed=failed,skipped=skipped,
                self_id_known=any(UUID.fullmatch(s) for s in exclude if s),
                items=rows[:getattr(args,'recent',None)])
