from __future__ import annotations
import argparse, hashlib, json, re, sqlite3, sys, zipfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from . import __version__

SCHEMA = "1"
NAME_PATTERN = re.compile(r"^conversations?(?:[-_]\d+)?\.json$", re.I)
# Conservative screening, not a comprehensive secret scanner. Never log matches.
SECRET = re.compile(r"(?:\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}|\b(?:ghp_|github_pat_)[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:密码|验证码|访问密钥|api\s*key|password|verification\s*code|access\s*token)\s*[:：=]\s*\S+)", re.I)

DDL = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY,filename TEXT NOT NULL, bytes INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS snapshots(conversation_id TEXT NOT NULL,hash TEXT NOT NULL,metadata TEXT NOT NULL,PRIMARY KEY(conversation_id,hash));
CREATE TABLE IF NOT EXISTS snapshot_sources(conversation_id TEXT NOT NULL,hash TEXT NOT NULL,source_id TEXT NOT NULL,member TEXT NOT NULL,ordinal INTEGER NOT NULL,PRIMARY KEY(conversation_id,hash,source_id,member,ordinal));
CREATE TABLE IF NOT EXISTS versions(conversation_id TEXT NOT NULL,node_id TEXT NOT NULL,hash TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(conversation_id,node_id,hash));
CREATE TABLE IF NOT EXISTS snapshot_nodes(conversation_id TEXT NOT NULL,snapshot_hash TEXT NOT NULL,node_id TEXT NOT NULL,version_hash TEXT NOT NULL,PRIMARY KEY(conversation_id,snapshot_hash,node_id));
CREATE TABLE IF NOT EXISTS assets(source_id TEXT NOT NULL,member TEXT NOT NULL,size INTEGER NOT NULL,PRIMARY KEY(source_id,member));
CREATE TABLE IF NOT EXISTS issues(id TEXT PRIMARY KEY,source_id TEXT NOT NULL,code TEXT NOT NULL,location TEXT NOT NULL);
"""

def canon(obj): return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)
def digest(obj): return hashlib.sha256(canon(obj).encode('utf-8')).hexdigest()
def file_hash(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()
def now(): return datetime.now(timezone.utc).isoformat()
def write_atomic(path,text):
    tmp=path.with_name(path.name+'.tmp')
    with tmp.open('w',encoding='utf-8',newline='') as f: f.write(text)
    tmp.replace(path)
def jsonl(items): return ''.join(canon(x)+'\n' for x in items)
def text_id(value): return value if isinstance(value,str) and value else None

def connect(work, policy=None):
    work.mkdir(parents=True,exist_ok=True); db=sqlite3.connect(work/'ledger.sqlite3'); db.row_factory=sqlite3.Row
    db.executescript(DDL)
    db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',('schema',SCHEMA))
    if db.execute('SELECT value FROM settings WHERE key=?',('schema',)).fetchone()[0]!=SCHEMA: raise ValueError('Unsupported ledger schema')
    if policy is not None:
        p=canon(policy); db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',('policy',p))
        if db.execute('SELECT value FROM settings WHERE key=?',('policy',)).fetchone()[0]!=p: raise ValueError('Exclusion policy changed; use a fresh private work directory to avoid stale output.')
    db.commit(); return db

def issue(db,source,code,loc):
    db.execute('INSERT OR IGNORE INTO issues VALUES (?,?,?,?)',(digest([source,code,loc]),source,code,loc))

def safe_ref(obj):
    """Retain asset identifiers and metadata, not arbitrary embedded binary/text."""
    if not isinstance(obj,dict): return {}
    allowed=('asset_pointer','file_id','id','name','filename','mime_type','content_type','size_bytes','width','height')
    return {k:obj[k] for k in allowed if k in obj and isinstance(obj[k],(str,int,float,bool)) and not (isinstance(obj[k],str) and SECRET.search(obj[k]))}

def unpack_content(msg, excluded):
    role=(msg.get('author') or {}).get('role') if isinstance(msg.get('author'),dict) else None
    content=msg.get('content'); parts=[]; refs=[]; notes=[]
    if isinstance(content,dict):
        raw=content.get('parts')
        if not isinstance(raw,list):
            if isinstance(content.get('text'),str): raw=[content['text']]
            else: raw=[]; notes.append('unsupported_content_shape')
    elif isinstance(content,str): raw=[content]
    else: raw=[]; notes.append('unsupported_content_shape')
    for i,p in enumerate(raw):
        s=p if isinstance(p,str) else (p.get('text') if isinstance(p,dict) and p.get('content_type') in ('text','input_text','output_text','audio_transcription') else None)
        if isinstance(s,str):
            if role not in ('user','assistant'):
                parts.append({'index':i,'status':'role_not_extracted'}); continue
            if excluded or SECRET.search(s):
                parts.append({'index':i,'status':'excluded' if excluded else 'credential_candidate'}); notes.append('excluded_text' if excluded else 'credential_candidate'); continue
            parts.append({'index':i,'status':'text','text':s})
        elif isinstance(p,dict):
            ref=safe_ref(p)
            if ref and (any(k in ref for k in ('asset_pointer','file_id','id')) or 'image' in str(ref.get('content_type','')) or 'audio' in str(ref.get('content_type',''))):
                refs.append({'part_index':i,**ref}); parts.append({'index':i,'status':'asset_reference'})
            else:
                parts.append({'index':i,'status':'unsupported_part'}); notes.append('unsupported_part')
        else:
            parts.append({'index':i,'status':'unsupported_part'}); notes.append('unsupported_part')
    meta=msg.get('metadata')
    if isinstance(meta,dict) and isinstance(meta.get('attachments'),list):
        for p in meta['attachments']:
            ref=safe_ref(p)
            if ref: refs.append({'origin':'metadata.attachments',**ref})
            else: notes.append('unsupported_attachment_metadata')
    if role not in ('user','assistant','system','tool','developer'): notes.append('unknown_role')
    return role,parts,refs,notes

def parse_conversation(db,source,member,ordinal,c,exclusions,stats):
    loc=f'{member}#{ordinal}'
    if not isinstance(c,dict) or not isinstance(c.get('mapping'),dict): issue(db,source,'unsupported_conversation',loc); stats['unsupported_conversations']+=1; return
    cid=text_id(c.get('conversation_id')) or text_id(c.get('id'))
    if not cid:
        # No invented cross-export identity. Quarantine rather than silently conflate.
        issue(db,source,'missing_conversation_id',loc); stats['unsupported_conversations']+=1; return
    mapping=c['mapping']; nodes={}; versions={}
    derived={k:[] for k in mapping}
    for child,n in mapping.items():
        if isinstance(n,dict) and isinstance(n.get('parent'),str) and n['parent'] in derived: derived[n['parent']].append(child)
    for key,node in mapping.items():
        nloc=f'{loc}/{key}'
        if not isinstance(key,str) or not isinstance(node,dict): issue(db,source,'invalid_node',nloc); continue
        mid=None; message=node.get('message'); payload={'node_id':key,'parent':node.get('parent'),'children':node.get('children',derived[key]),'children_origin':'exported' if 'children' in node else 'derived_from_parent'}
        if isinstance(message,dict):
            mid=text_id(message.get('id')); excluded=mid in exclusions or key in exclusions
            role,parts,refs,notes=unpack_content(message,excluded)
            payload.update(message_id=mid,role=role,create_time=message.get('create_time'),update_time=message.get('update_time'),parts=parts,attachments=refs)
            if not mid: issue(db,source,'missing_message_id',nloc)
            for note in set(notes): issue(db,source,note,nloc)
            stats['messages_seen']+=1
            if role=='user': stats['user_messages_seen']+=1
        elif message is None: payload['message_id']=None; payload['role']=None
        else: issue(db,source,'unsupported_message',nloc); payload['message_id']=None; payload['role']=None
        # Full raw-node hash differentiates edits even if a screened text part is withheld.
        vh=digest(node); nodes[key]=payload; versions[key]=vh
        cur=db.execute('INSERT OR IGNORE INTO versions VALUES (?,?,?,?)',(cid,key,vh,canon(payload)))
        stats['new_node_versions']+=cur.rowcount
    for key,p in nodes.items():
        parent=p.get('parent'); children=p.get('children')
        if parent is not None and (not isinstance(parent,str) or parent not in nodes): issue(db,source,'missing_parent',f'{loc}/{key}')
        if not isinstance(children,list): issue(db,source,'invalid_children',f'{loc}/{key}')
        else:
            for child in children:
                if not isinstance(child,str) or child not in nodes: issue(db,source,'missing_child',f'{loc}/{key}')
                elif nodes[child].get('parent')!=key: issue(db,source,'inconsistent_parent_child',f'{loc}/{key}')
    # Follow the explicitly exported current branch, not timestamps.
    current=c.get('current_node'); active=[]; visited=set(); cursor=current
    while cursor is not None:
        if not isinstance(cursor,str) or cursor not in nodes: issue(db,source,'invalid_current_path',loc); break
        if cursor in visited: issue(db,source,'cycle_current_path',loc); break
        visited.add(cursor); active.append(cursor); cursor=nodes[cursor].get('parent')
    active.reverse()
    title=c.get('title') if isinstance(c.get('title'),str) else ''
    if SECRET.search(title): title='[标题含疑似凭证，已排除]'
    metadata={'conversation_id':cid,'title':title,'create_time':c.get('create_time'),'update_time':c.get('update_time'),'current_node':current,'active_path':active,'node_count':len(nodes),'branch_points':[k for k,p in nodes.items() if isinstance(p['children'],list) and len(p['children'])>1]}
    sh=digest({'metadata':metadata,'versions':versions}); db.execute('INSERT OR IGNORE INTO conversations VALUES (?)',(cid,))
    stats['new_snapshots']+=db.execute('INSERT OR IGNORE INTO snapshots VALUES (?,?,?)',(cid,sh,canon(metadata))).rowcount
    db.execute('INSERT OR IGNORE INTO snapshot_sources VALUES (?,?,?,?,?)',(cid,sh,source,member,ordinal))
    db.executemany('INSERT OR IGNORE INTO snapshot_nodes VALUES (?,?,?,?)',[(cid,sh,k,v) for k,v in versions.items()]); stats['conversations_seen']+=1

def conversation_list(obj):
    if isinstance(obj,list): return obj
    if isinstance(obj,dict):
        if isinstance(obj.get('conversations'),list): return obj['conversations']
        if 'mapping' in obj: return [obj]
    raise ValueError('unsupported top-level JSON shape')

def process_json(db,source,name,f,excluded,stats):
    try: items=conversation_list(json.load(f))
    except (ValueError,UnicodeError,RecursionError): issue(db,source,'unreadable_or_unsupported_json',name); stats['failed_members']+=1; return
    stats['json_members']+=1
    for ordinal,c in enumerate(items):
        # Isolate malformed conversations; never leave partial rows for one.
        before=stats.copy(); db.execute('SAVEPOINT conversation')
        try: parse_conversation(db,source,name,ordinal,c,excluded,stats)
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError,OverflowError):
            db.execute('ROLLBACK TO conversation'); stats.clear(); stats.update(before); issue(db,source,'malformed_conversation',f'{name}#{ordinal}'); stats['unsupported_conversations']+=1
        finally: db.execute('RELEASE conversation')

def ingest(db,path,excluded):
    source=file_hash(path); stats=Counter(); db.execute('INSERT OR IGNORE INTO sources VALUES (?,?,?)',(source,path.name,path.stat().st_size))
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            entries=[i for i in z.infolist() if not i.is_dir()]; found=False
            names=Counter(i.filename for i in entries)
            for i in entries:
                n=i.filename
                if names[n]>1:
                    issue(db,source,'duplicate_zip_member_name',n); continue
                if NAME_PATTERN.fullmatch(PurePosixPath(n).name):
                    found=True
                    # No extraction, no path traversal. A guard against very large members.
                    if i.file_size>2*1024**3: issue(db,source,'json_member_over_2GiB',n); stats['failed_members']+=1; continue
                    try:
                        with z.open(i) as f: process_json(db,source,n,f,excluded,stats)
                    except (OSError,RuntimeError,zipfile.BadZipFile,NotImplementedError): issue(db,source,'zip_member_read_failed',n); stats['failed_members']+=1
                else: db.execute('INSERT OR IGNORE INTO assets VALUES (?,?,?)',(source,n,i.file_size))
            if not found: issue(db,source,'no_recognized_conversation_json',path.name); stats['failed_members']+=1
    elif path.suffix.lower()=='.json':
        with path.open('rb') as f: process_json(db,source,path.name,f,excluded,stats)
    else: raise ValueError('Input must be a ChatGPT ZIP or conversation JSON file')
    return source,stats

def rowdicts(db,q,args=()): return [dict(r) for r in db.execute(q,args)]
def fence(s):
    # JSONL is the canonical lossless representation; Markdown is a reading view.
    longest=max([len(x) for x in re.findall(r'`+',s)]+[2]); f='`'*(longest+1)
    return f+'text\n'+s+('' if s.endswith('\n') else '\n')+f+'\n'

def output(db,work,run=None):
    processed=work/'processed'; memory=work/'memory'; reports=work/'reports'
    for d in (processed,memory,reports): d.mkdir(exist_ok=True)
    versions=[]
    for r in db.execute('SELECT * FROM versions ORDER BY conversation_id,node_id,hash'):
        versions.append({'conversation_id':r['conversation_id'],'version_hash':r['hash'],**json.loads(r['payload'])})
    snaps=[]
    for r in db.execute('SELECT * FROM snapshots ORDER BY conversation_id,hash'):
        p=json.loads(r['metadata']); p['snapshot_hash']=r['hash']; p['node_versions']=dict(db.execute('SELECT node_id,version_hash FROM snapshot_nodes WHERE conversation_id=? AND snapshot_hash=? ORDER BY node_id',(r['conversation_id'],r['hash'])).fetchall()); p['sources']=rowdicts(db,'SELECT source_id,member,ordinal FROM snapshot_sources WHERE conversation_id=? AND hash=? ORDER BY source_id,member,ordinal',(r['conversation_id'],r['hash'])); snaps.append(p)
    write_atomic(processed/'message_versions.jsonl',jsonl(versions)); write_atomic(processed/'conversation_snapshots.jsonl',jsonl(snaps))
    write_atomic(processed/'asset_manifest.jsonl',jsonl(rowdicts(db,'SELECT * FROM assets ORDER BY source_id,member')))
    write_atomic(processed/'sources.jsonl',jsonl(rowdicts(db,'SELECT * FROM sources ORDER BY id')))
    issues=rowdicts(db,'SELECT code,source_id,location FROM issues ORDER BY code,source_id,location'); write_atomic(reports/'issues.jsonl',jsonl(issues))
    # One physical Markdown archive per conversation; user text once per distinct content version.
    by_conv={}
    for v in versions: by_conv.setdefault(v['conversation_id'],[]).append(v)
    snap_by={}
    for s in snaps: snap_by.setdefault(s['conversation_id'],[]).append(s)
    for cid,ss in snap_by.items():
        vv=by_conv.get(cid,[]); lines=['# 会话文字档案\n',f'会话 ID：`{cid}`\n','此文件是读取视图。分支关系与原文精确字节以 JSONL 为准；不把各分支拼成单一时间线。\n','## 导出快照\n']
        for s in ss: lines.append(f'- 快照 `{s["snapshot_hash"]}`；标题：{s["title"]}；当前节点：`{s["current_node"]}`；分支点：{len(s["branch_points"])}\n')
        lines.append('\n## 用户原文（按节点和内容版本列出，非时间线）\n')
        seen=set()
        for v in vv:
            if v.get('role')!='user': continue
            sig=(v['node_id'],digest(v.get('parts',[])),digest(v.get('attachments',[])))
            if sig in seen: continue
            seen.add(sig); lines.append(f'\n### 消息 `{v.get("message_id")}` / 节点 `{v["node_id"]}`\n版本：`{v["version_hash"]}`；时间（原始值）：{v.get("create_time")}\n')
            for p in v.get('parts',[]):
                if p['status']=='text': lines.append(f'\n文字片段 {p["index"]}\n'+fence(p['text']))
                else: lines.append(f'\n片段 {p["index"]}：{p["status"]}\n')
            from .image_policy import filter_markdown_refs
            allowed_refs=filter_markdown_refs(db,cid,v['node_id'],v.get('attachments',[]))
            if allowed_refs: lines.append('\n附件引用（待文字化，未嵌入图片）：\n'+fence(canon(allowed_refs)))
        write_atomic(memory/(hashlib.sha256(cid.encode()).hexdigest()+'.md'),'\n'.join(lines))
    users=[v for v in versions if v.get('role')=='user']; assistants=[v for v in versions if v.get('role')=='assistant']
    report={'engine_version':__version__,'generated_at':now(),'conversations':len(snaps) and len(snap_by) or 0,'snapshots':len(snaps),'node_versions':len(versions),'user_node_versions':len(users),'assistant_node_versions':len(assistants),'user_text_parts':sum(p['status']=='text' for v in users for p in v.get('parts',[])),'user_text_utf8_bytes':sum(len(p['text'].encode('utf-8')) for v in users for p in v.get('parts',[]) if p['status']=='text'),'user_attachment_references':sum(len(v.get('attachments',[])) for v in users),'snapshots_with_branches':sum(bool(s['branch_points']) for s in snaps),'issue_counts':dict(Counter(x['code'] for x in issues)),'zip_other_members':db.execute('SELECT count(*) FROM assets').fetchone()[0],'run':run,'limitations':['V0.1: no OCR, semantic summaries, entity merging or Notion writes. Assistant text in private processed JSONL/SQLite is staging, not final memory.','Missing assets, unsupported parts and credential candidates are tracked; credential screening is not exhaustive.','Multiple export snapshots are kept; no inferred latest state or cross-conversation identity merging.']}
    write_atomic(reports/'inventory.json',json.dumps(report,ensure_ascii=False,indent=2)+'\n'); return report

def main(argv=None):
    parser=argparse.ArgumentParser(description='PAME — local import (no network)'); parser.add_argument('--version',action='version',version=__version__)
    sub=parser.add_subparsers(dest='cmd',required=True); imp=sub.add_parser('import',help='parse ZIP/JSON into a private data directory'); imp.add_argument('inputs',nargs='+',type=Path); imp.add_argument('--workdir',required=True,type=Path); imp.add_argument('--exclude-message-id',action='append',default=[])
    rep=sub.add_parser('report',help='rebuild outputs from existing ledger'); rep.add_argument('--workdir',required=True,type=Path)
    args=parser.parse_args(argv); work=args.workdir.expanduser().resolve(); repo=Path(__file__).resolve().parent.parent
    if work==repo or repo in work.parents: parser.error('Keep real data outside the source repository (--workdir).')
    if args.cmd=='report' and not (work/'ledger.sqlite3').exists(): parser.error('No ledger found in workdir.')
    try:
        with connect(work,{'exclude_message_ids':sorted(set(args.exclude_message_id))} if args.cmd=='import' else None) as db:
            run=None
            if args.cmd=='import':
                run=[]
                for p in args.inputs:
                    p=p.expanduser().resolve(); sid,stats=ingest(db,p,set(args.exclude_message_id)); run.append({'source_id':sid,**stats}); db.commit()
            report=output(db,work,run)
        print(json.dumps(report,ensure_ascii=False,indent=2)); return 2 if run and any(x.get('failed_members',0) or x.get('unsupported_conversations',0) for x in run) else 0
    except (OSError,ValueError,sqlite3.Error,zipfile.BadZipFile) as e:
        print(f'Import failed ({type(e).__name__}). Check input, private directory and policy. No secret content printed.',file=sys.stderr); return 1
if __name__=='__main__': raise SystemExit(main())
