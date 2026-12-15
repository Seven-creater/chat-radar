"""Single-host chat reader. Use python3 -B run.py --detect for a no-read check."""
import argparse
import json
import os
from pathlib import Path
import sqlite3

HOSTS = ('codex', 'workbuddy', 'trae', 'zcode', 'claude', 'doubaowork')


def detect(script, env, requested=None):
    # Match the skill installation, never the user's project name or history files.
    root = Path(script).absolute().parents[1]
    folder = root.parent.parent.name
    evidence = set()
    if root.parent.name == 'skills' and folder in {'.'+h for h in HOSTS}:
        evidence.add(folder[1:])
    if root.parent.parts[-4:] == ('.doubaowork', 'agent_mode', 'workspace', '.user_skills'):
        evidence.add('doubaowork')
    if env.get('CODEX_THREAD_ID'):
        evidence.add('codex')
    if env.get('CLAUDECODE') == '1' or env.get('CLAUDE_CODE_SESSION_ID'):
        evidence.add('claude')
    if requested:
        evidence.add(requested)
    if len(evidence) != 1:
        raise ValueError('宿主未知或识别冲突，未读取任何对话。请检查当前应用及技能安装路径。')
    return evidence.pop()


def run(args):
    host = detect(__file__, os.environ, args.host)
    result = {'host':host}
    if args.detect:
        return result
    if host == 'claude':
        import claude_code
        return dict(result, **claude_code.collect(args))
    if getattr(args,'recent',None) is not None:
        raise ValueError('--recent 仅适用于 Claude Code')
    if host == 'doubaowork':
        return dict(result, local_reader=False, native=[
            'im_list_conversations', 'im_search_conversation', 'im_get_conversation_messages'
        ])
    if host == 'codex':
        return dict(result, native=['list_threads','read_thread'],
                    exclude=os.environ.get('CODEX_THREAD_ID') or args.exclude)
    if host == 'trae':
        if args.project or args.only or args.index:
            raise ValueError('Trae 本地快照不能可靠限定项目、索引或单个 ID。请使用有归属的原生记录。')
        import trae_cn
        if not (trae_cn.MEM.is_dir() or trae_cn.SNAP.is_dir()):
            raise ValueError('找不到本机 Trae CN 的记忆或快照目录。')
        return dict(result, **trae_cn.collect(args.exclude))
    import local_db
    items = local_db.collect(host, args.project, args.exclude, args.only, args.index)
    return dict(result,count=len(items),items=items)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host',choices=HOSTS,help='仅在公共安装目录中由已知宿主指定')
    p.add_argument('--detect',action='store_true')
    p.add_argument('--exclude')
    p.add_argument('--only')
    p.add_argument('--recent',type=int)
    p.add_argument('--index',action='store_true')
    p.add_argument('--project',type=lambda s:str(Path(s).expanduser().resolve()))
    try:
        print(json.dumps(run(p.parse_args()),ensure_ascii=False,indent=2))
    except (ValueError,sqlite3.Error,OSError) as e:
        p.error(str(e))
