"""Versioned local incremental memories. No mutation of historical files or Notion."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3

from .cli import SECRET
from .incremental_sources import notion_id

CATEGORIES=['01 全局档案','02 人物与关系','03 公司与业务','04 技术与项目','05 学习知识','06 个人事务','07 纠错与规则变更']
EXTRA_SECRET=re.compile(r'\b(?:ntn_|secret_)[A-Za-z0-9_-]{20,}')
DDL='''
CREATE TABLE IF NOT EXISTS i2_records (
 record_key TEXT PRIMARY KEY,provider TEXT,external_id TEXT,title TEXT,category TEXT,priority TEXT,
 created_time TEXT,remote_edited TEXT,meta_hash TEXT,applied_version TEXT,latest_version TEXT,
 body_hash TEXT,local_path TEXT,status TEXT,duplicate_of TEXT,updated_at TEXT);
CREATE TABLE IF NOT EXISTS i2_versions (
 record_key TEXT,version_hash TEXT,seq INTEGER,body_hash TEXT,metadata_json TEXT,snapshot_path TEXT,
 status TEXT,observed_at TEXT,PRIMARY KEY(record_key,version_hash),UNIQUE(record_key,seq));
CREATE TABLE IF NOT EXISTS i2_blobs (body_hash TEXT PRIMARY KEY,local_path TEXT,payload_path TEXT,owner_key TEXT);
CREATE TABLE IF NOT EXISTS i2_files (path TEXT PRIMARY KEY,base_hash TEXT,pending_hash TEXT,role TEXT);
CREATE TABLE IF NOT EXISTS i2_conflicts (
 id TEXT PRIMARY KEY,record_key TEXT,version_hash TEXT,path TEXT,reason TEXT,local_hash TEXT,
 incoming_hash TEXT,candidate_path TEXT,state TEXT,created_at TEXT);
CREATE TABLE IF NOT EXISTS i2_links (
 record_key TEXT,version_hash TEXT,ordinal INTEGER,target_id TEXT,url TEXT,label TEXT,
 local_paths TEXT,status TEXT,PRIMARY KEY(record_key,version_hash,ordinal));
CREATE TABLE IF NOT EXISTS i2_facts (
 record_key TEXT,version_hash TEXT,kind TEXT,ordinal INTEGER,payload TEXT,active INTEGER,
 PRIMARY KEY(record_key,version_hash,kind,ordinal));
CREATE TABLE IF NOT EXISTS i2_sources (
 source_key TEXT PRIMARY KEY,watermark TEXT,cursor TEXT,lower_bound TEXT,upper_bound TEXT,status TEXT);
CREATE TABLE IF NOT EXISTS i2_queue (
 record_key TEXT PRIMARY KEY,source_key TEXT,metadata TEXT,meta_hash TEXT,status TEXT,error TEXT);
CREATE TABLE IF NOT EXISTS i2_runs (id TEXT PRIMARY KEY,started_at TEXT,ended_at TEXT,transport TEXT,status TEXT,summary TEXT);
'''


def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def sha(value):return hashlib.sha256(value.encode('utf-8') if isinstance(value,str) else value).hexdigest()
def fingerprint(value):return sha(canonical(value))
def now():return datetime.now(timezone.utc).isoformat()
def atomic(path,text):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_name(path.name+'.tmp')
    with tmp.open('w',encoding='utf-8',newline='') as stream:
        stream.write(text);stream.flush();os.fsync(stream.fileno())
    tmp.replace(path)
def link(path,from_path,label):return '['+label.replace(']','\\]')+'](<'+os.path.relpath(path,Path(from_path).parent)+'>)'


class LocalConflict(RuntimeError):
    def __init__(self,path,reason):self.path=str(path);self.reason=reason;super().__init__(reason)


class MemoryStore:
    def __init__(self,root,config):
        self.root=Path(root).resolve();self.config=config;self.work=self.root/'02-Processed/batch9'
        self.memory=self.root/'03-Memory';self.work.mkdir(parents=True,exist_ok=True)
        (self.root/'04-Index').mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.root/'04-Index/ledger.sqlite3',timeout=30);self.db.row_factory=sqlite3.Row
        self.db.executescript(DDL);self.db.commit();self.changed=[];self.counters=Counter()
        self.tables={x[0] for x in self.db.execute("select name from sqlite_master where type='table'")}

    def close(self):self.db.close()

    def classification(self,env):
        ident=env['external_id'];title=env.get('title','')
        if ident in self.config.get('test_page_ids',[]) or any(title.startswith(x) for x in self.config.get('test_title_prefixes',['【虚构测试】'])):
            return 'isolated_test'
        if ident in self.config.get('excluded_page_ids',[]) or env.get('excluded_image_derived') or env.get('policy_status')=='excluded':return 'excluded'
        if env.get('archived'):return 'archived_source'
        if env.get('content_type') in ('thoughts','reasoning_recap'):return 'hidden_content_metadata_only'
        text=canonical({'title':title,'body':env.get('body'),'properties':env.get('properties',{})})
        if SECRET.search(text) or EXTRA_SECRET.search(text):return 'credential_candidate'
        if not env.get('body'):return 'missing_body'
        if env['body'].get('unsupported'):return 'unsupported_content_review'
        return 'real'

    def metadata_hash(self,env):
        return fingerprint({k:env.get(k) for k in ['title','memory_type','created_time','last_edited_time','properties','archived']})

    def managed_write(self,path,text,role):
        path=Path(path).resolve()
        if self.memory not in path.parents:raise ValueError('Managed Markdown must stay inside the local memory directory')
        intended=sha(text);key=str(path.relative_to(self.root));row=self.db.execute('SELECT * FROM i2_files WHERE path=?',(key,)).fetchone()
        current=sha(path.read_bytes()) if path.exists() else None
        if current==intended:
            self.db.execute('INSERT OR REPLACE INTO i2_files VALUES (?,?,NULL,?)',(key,intended,role));self.db.commit();return False
        if current is not None:
            if not row:raise LocalConflict(path,'unmanaged_existing_file')
            if current not in (row['base_hash'],row['pending_hash']):raise LocalConflict(path,'local_file_modified')
        self.db.execute('INSERT OR REPLACE INTO i2_files VALUES (?,?,?,?)',(key,row['base_hash'] if row else None,intended,role));self.db.commit()
        atomic(path,text)
        if sha(path.read_bytes())!=intended:raise IOError('Local writeback hash mismatch')
        self.db.execute('UPDATE i2_files SET base_hash=?,pending_hash=NULL WHERE path=?',(intended,key));self.db.commit()
        self.changed.append(key);return True

    def immutable(self,path,value):
        text=canonical(value)+'\n';path=Path(path)
        if path.exists():
            if path.read_bytes()!=text.encode():raise LocalConflict(path,'immutable_cache_modified')
        else:atomic(path,text)

    def conflict(self,key,version,path,text,reason):
        path=Path(path);local_hash=sha(path.read_bytes()) if path.exists() else None
        ident=fingerprint([key,version,str(path),local_hash,sha(text)])
        candidate=self.work/'conflicts'/(ident+'.md');atomic(candidate,text)
        self.db.execute('INSERT OR IGNORE INTO i2_conflicts VALUES (?,?,?,?,?,?,?,?,?,?)',
                        (ident,key,version,str(path),reason,local_hash,sha(text),str(candidate),'open',now()))
        self.db.commit();self.counters['conflicts']+=1

    def related(self,env):
        found=[];seen=set()
        for ref in env['body'].get('links',[]):
            url=ref.get('url','');ident=notion_id(url) if 'notion.' in url else None
            key=(ident,url)
            if key in seen:continue
            seen.add(key);paths=[];state='external_reference' if not ident else 'remote_only'
            if ident and 'n7_pages' in self.tables and 'n7_files' in self.tables:
                rows=self.db.execute("SELECT local_id FROM n7_pages WHERE replace(notion_id,'-','')=?",(ident,)).fetchall()
                for row in rows:
                    for f in self.db.execute('SELECT local_path FROM n7_files WHERE EXISTS (SELECT 1 FROM json_each(n7_files.page_ids) WHERE value=?)',(row['local_id'],)):
                        p=Path(f['local_path']);p=p if p.is_absolute() else self.memory/p
                        if p.is_file() and self.memory in p.resolve().parents:paths.append(str(p.relative_to(self.root)))
                if paths:state='linked_existing_history'
            found.append({'target_id':ident,'url':url,'label':ref.get('label') or '来源','local_paths':sorted(set(paths)),'status':state})
        return found

    def render_record(self,env,version,seq,category,priority,body_path,refs,observed_at):
        path=self.memory/category/'增量记忆'/env['provider']/self.filename(env)
        lines=['# '+env['title'],'',
               '- 来源平台：'+env['provider']+'；传输：'+env['transport'],
               '- 稳定来源ID：`'+env['external_id']+'`',
               '- 来源数据库/集合：`'+str(env.get('source_id','unknown'))+'`',
               '- 原生分类：'+env.get('memory_type','Unknown')+'；本地主分类：'+category+'；优先级：'+priority,
               '- 创建时间：'+str(env.get('created_time') or '未知'),
               '- 来源最后修改时间：'+str(env.get('last_edited_time') or '未知'),
               '- 本地版本：'+str(seq)+'；版本ID：`'+version+'`',
               '- 本地观察时间：'+observed_at,
               '- 同步状态：已同步到本地；正文中原有“本地同步待后续”等文字按源版本保留，未回写Notion。',
               '- 内容性质：原生短记忆/来源记录；保留原有事实、分析、纠错及不确定性标签，不新增事实认证。','']
        if env.get('url'):lines+=['[原始Notion/来源页面](<'+env['url']+'>)','']
        lines+=['## 完整短记忆正文','',link(body_path,path,'读取完整正文（按内容哈希唯一保存）'),'','## 已有详细历史关联','']
        for ref in refs:
            lines+=['- ['+ref['label'].replace(']','\\]')+'](<'+ref['url']+'>)；'+ref['status']]
            for p in ref['local_paths']:lines+=['  - '+link(self.root/p,path,Path(p).name)]
        if not refs:lines+=['来源未提供详细档案链接，不推测补建。']
        return path,'\n'.join(lines)+'\n'

    def filename(self,env):
        ident=env['external_id']
        safe=ident if re.fullmatch(r'[A-Za-z0-9_-]{1,80}',ident) else sha(ident)[:32]
        return safe+'.md'

    def apply(self,env):
        key=env['provider']+':'+env['external_id'];meta_hash=self.metadata_hash(env);status=self.classification(env)
        old=self.db.execute('SELECT * FROM i2_records WHERE record_key=?',(key,)).fetchone()
        if status!='real':
            title='[凭证候选未保存]' if status=='credential_candidate' else env.get('title','')
            if not old:
                self.db.execute('INSERT INTO i2_records(record_key,provider,external_id,title,created_time,remote_edited,meta_hash,status,updated_at) VALUES (?,?,?,?,?,?,?,?,?)',
                                (key,env['provider'],env['external_id'],title,env.get('created_time'),env.get('last_edited_time'),meta_hash,status,now()))
            else:self.db.execute('UPDATE i2_records SET status=?,updated_at=? WHERE record_key=?',(status,now(),key))
            self.db.execute('UPDATE i2_facts SET active=0 WHERE record_key=?',(key,))
            self.db.commit();self.counters[status]+=1;return status
        override=self.config.get('overrides',{}).get(env['external_id'],{})
        category=override.get('category',{'Profile':CATEGORIES[0],'Preference':CATEGORIES[0],'People':CATEGORIES[1],'Work':CATEGORIES[3]}.get(env.get('memory_type'),CATEGORIES[5]))
        if category not in CATEGORIES:raise ValueError('Unknown category')
        priority=override.get('priority','P2');body={k:env['body'].get(k) for k in ('text','markdown','links')};body_hash=fingerprint(body)
        # Every source ID retains its own provenance; identical bodies share one immutable Markdown.
        identity={k:v for k,v in env.items() if k not in ('raw_snapshot','body')};version=fingerprint({'metadata':identity,'body_hash':body_hash})
        cached=self.db.execute('SELECT * FROM i2_versions WHERE record_key=? AND version_hash=?',(key,version)).fetchone()
        body_path=self.memory/CATEGORIES[0]/'增量记忆/正文'/(body_hash+'.md')
        if old and old['applied_version']==version:
            # No remote/history reread. Only the two managed incremental artifacts are checked locally.
            dirty=False
            for path in [self.root/old['local_path'],body_path]:
                entry=self.db.execute('SELECT base_hash FROM i2_files WHERE path=?',(str(path.relative_to(self.root)),)).fetchone()
                if not path.exists() or not entry or sha(path.read_bytes())!=entry['base_hash']:dirty=True
            state='local_modified' if dirty else 'synced'
            self.db.execute('UPDATE i2_records SET status=?,meta_hash=?,updated_at=? WHERE record_key=?',(state,meta_hash,now(),key));self.db.commit()
            self.counters['unchanged' if not dirty else state]+=1;return state
        seq=cached['seq'] if cached else self.db.execute('SELECT coalesce(max(seq),0)+1 FROM i2_versions WHERE record_key=?',(key,)).fetchone()[0]
        observed=cached['observed_at'] if cached else now()
        snapshot=self.work/'versions'/sha(key)/(version+'.json')
        refs=self.related(env);path,record_md=self.render_record(env,version,seq,category,priority,body_path,refs,observed)
        body_md='# 增量短记忆原文\n\n'+body['markdown']+'\n'
        if not cached:
            self.immutable(snapshot,{'record':env,'body_hash':body_hash,'version_hash':version,'sequence':seq,'observed_at':observed})
            self.db.execute('INSERT INTO i2_versions VALUES (?,?,?,?,?,?,?,?)',(key,version,seq,body_hash,canonical(identity),str(snapshot),'staged',observed));self.db.commit()
        if not old:
            self.db.execute('INSERT INTO i2_records(record_key,provider,external_id,title,status,updated_at) VALUES (?,?,?,?,?,?)',
                            (key,env['provider'],env['external_id'],env['title'],'staged',now()));self.db.commit()
        try:
            # Missing previously published files are local changes, not permission to overwrite.
            if old and old['applied_version']:
                prior_paths=[self.root/old['local_path'],self.memory/CATEGORIES[0]/'增量记忆/正文'/(old['body_hash']+'.md')]
                for prior in prior_paths:
                    if not prior.exists():raise LocalConflict(prior,'previous_local_file_deleted')
            # Preflight both files before publishing a newer remote version.
            for candidate,text in [(path,record_md),(body_path,body_md)]:
                row=self.db.execute('SELECT * FROM i2_files WHERE path=?',(str(candidate.relative_to(self.root)),)).fetchone()
                current=sha(candidate.read_bytes()) if candidate.exists() else None
                if current is not None and current!=sha(text) and (not row or current not in (row['base_hash'],row['pending_hash'])):
                    raise LocalConflict(candidate,'local_edit_or_unmanaged_file')
            # The old body's local edits also prevent replacing the record with a new cloud version.
            if old and old['body_hash'] and old['body_hash']!=body_hash:
                previous=self.memory/CATEGORIES[0]/'增量记忆/正文'/(old['body_hash']+'.md')
                managed=self.db.execute('SELECT base_hash FROM i2_files WHERE path=?',(str(previous.relative_to(self.root)),)).fetchone()
                if previous.exists() and managed and sha(previous.read_bytes())!=managed['base_hash']:
                    raise LocalConflict(previous,'local_body_changed_while_remote_updated')
            blob=self.db.execute('SELECT * FROM i2_blobs WHERE body_hash=?',(body_hash,)).fetchone()
            payload=self.work/'blobs'/(body_hash+'.json');self.immutable(payload,body)
            self.managed_write(body_path,body_md,'canonical_incremental_body')
            self.managed_write(path,record_md,'source_record')
            duplicate=blob['owner_key'] if blob and blob['owner_key']!=key else None
            self.db.execute('INSERT OR IGNORE INTO i2_blobs VALUES (?,?,?,?)',(body_hash,str(body_path.relative_to(self.root)),str(payload),key))
            self.db.execute('''UPDATE i2_records SET title=?,category=?,priority=?,created_time=?,remote_edited=?,meta_hash=?,
                applied_version=?,latest_version=?,body_hash=?,local_path=?,status='synced',duplicate_of=?,updated_at=? WHERE record_key=?''',
                (env['title'],category,priority,env.get('created_time'),env.get('last_edited_time'),meta_hash,version,version,body_hash,
                 str(path.relative_to(self.root)),duplicate,now(),key))
            self.db.execute("UPDATE i2_versions SET status='published' WHERE record_key=? AND version_hash=?",(key,version))
            self.db.execute('UPDATE i2_facts SET active=0 WHERE record_key=?',(key,))
            for kind,entries in [('alias',override.get('aliases',env.get('aliases',[]))),('correction',override.get('corrections',env.get('corrections',[])))]:
                for index,item in enumerate(entries):
                    if not item.get('evidence') or item['evidence'] not in body['text']:
                        self.counters['index_evidence_needs_review']+=1;continue
                    self.db.execute('INSERT OR REPLACE INTO i2_facts VALUES (?,?,?,?,?,1)',(key,version,kind,index,canonical(item)))
            for i,ref in enumerate(refs):self.db.execute('INSERT OR REPLACE INTO i2_links VALUES (?,?,?,?,?,?,?,?)',
                (key,version,i,ref['target_id'],ref['url'],ref['label'],canonical(ref['local_paths']),ref['status']))
            self.db.execute("UPDATE i2_conflicts SET state='resolved_by_unchanged_local_base' WHERE record_key=? AND state='open'",(key,))
            self.db.commit();self.counters['updated' if old and old['applied_version'] else 'added']+=1
            if duplicate:self.counters['deduplicated_body']+=1
            return 'synced'
        except LocalConflict as exc:
            self.conflict(key,version,exc.path,record_md,exc.reason)
            self.db.execute("UPDATE i2_records SET latest_version=?,remote_edited=?,meta_hash=?,status='conflict',updated_at=? WHERE record_key=?",
                            (version,env.get('last_edited_time'),meta_hash,now(),key))
            self.db.execute("UPDATE i2_versions SET status='conflict' WHERE record_key=? AND version_hash=?",(key,version));self.db.commit();return 'conflict'

    def refresh_indexes(self):
        records=list(self.db.execute("SELECT * FROM i2_records WHERE applied_version IS NOT NULL AND status IN ('synced','local_modified','conflict') ORDER BY priority,title"))
        hub=self.memory/'INCREMENTAL_START_HERE.md'
        aliases=self.memory/CATEGORIES[0]/'增量记忆/人物别名索引.md';corrections=self.memory/CATEGORIES[6]/'增量记忆/纠错索引.md'
        lines=['# 增量记忆入口 · V0.2','', 'Notion→本地单向同步。正文按内容哈希唯一保存，来源记录保留ID、版本及时间。历史档案通过链接复用。','',
               link(aliases,hub,'人物别名索引')+' · '+link(corrections,hub,'纠错索引'),'','## 原生短记忆','']
        groups={}
        for row in records:
            item='- '+link(self.root/row['local_path'],hub,row['title'])+' · '+str(row['priority'])+' · '+row['status'];lines.append(item)
            groups.setdefault(row['category'],[]).append(row)
        lines+=['','虚构测试及未确认来源不进入此索引。来源原文中的“本地同步待后续”不代表本地当前状态；以此索引和台账为准。']
        generated=[(hub,'\n'.join(lines)+'\n')]
        for cat,rows in groups.items():
            p=self.memory/cat/'增量记忆/INDEX.md';content=['# '+cat+' · 增量记忆','']
            content += ['- '+link(self.root/x['local_path'],p,x['title']) for x in rows]
            generated.append((p,'\n'.join(content)+'\n'))
        for kind,p in [('alias',aliases),('correction',corrections)]:
            content=['# '+('人物别名索引' if kind=='alias' else '纠错索引'),'','仅收录来源中有逐字依据的索引项。上下文代号不能作为全局身份等同；页面修改时间不是事件发生时间。','']
            for row in self.db.execute('SELECT f.*,r.title,r.local_path FROM i2_facts f JOIN i2_records r USING(record_key) WHERE f.active=1 AND f.kind=? ORDER BY r.remote_edited',(kind,)):
                value=json.loads(row['payload']);content+=['- '+json.dumps(value,ensure_ascii=False)+' — '+link(self.root/row['local_path'],p,row['title'])]
            generated.append((p,'\n'.join(content)+'\n'))
        for path,text in generated:
            try:self.managed_write(path,text,'incremental_index')
            except LocalConflict as exc:self.conflict('index:'+str(path.relative_to(self.root)),sha(text),path,text,exc.reason)
        return str(hub)

    def report(self,transport):
        counts=dict(self.db.execute('SELECT status,count(*) FROM i2_records GROUP BY status'))
        return {'engine_version':'0.2.0','transport':transport,'records_by_state':counts,
                'applied_records':self.db.execute('SELECT count(*) FROM i2_records WHERE applied_version IS NOT NULL').fetchone()[0],
                'unique_bodies':self.db.execute('SELECT count(*) FROM i2_blobs').fetchone()[0],
                'versions':self.db.execute('SELECT count(*) FROM i2_versions').fetchone()[0],
                'active_aliases':self.db.execute("SELECT count(*) FROM i2_facts WHERE active=1 AND kind='alias'").fetchone()[0],
                'active_corrections':self.db.execute("SELECT count(*) FROM i2_facts WHERE active=1 AND kind='correction'").fetchone()[0],
                'open_conflicts':self.db.execute("SELECT count(*) FROM i2_conflicts WHERE state='open'").fetchone()[0],
                'changes':dict(self.counters),'changed_markdown_files':self.changed,
                'remote_write_calls':0,'historical_body_downloads':0,'generated_at':now()}
