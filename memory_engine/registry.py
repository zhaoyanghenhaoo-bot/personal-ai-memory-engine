"""V0.3 explicitly invoked Registry management. No background jobs or native DB writes."""
import argparse
import fcntl
import json
from pathlib import Path
import sqlite3
import subprocess
from .incremental_store import atomic, canonical, fingerprint, now, sha, EXTRA_SECRET
from .cli import SECRET
from .incremental_sources import ReadOnlyNotion, notion_id, render_blocks
from .notion_parallel import PooledREST
from .notion_migrate import UncertainWrite

TITLE='Personal Memory Registry'
MARKER='personal-memory-engine:registry:v0.3'
TEST_ID='fictional:registry-v03-loop-001'
DDL='''
CREATE TABLE IF NOT EXISTS r3_ops (op_key TEXT PRIMARY KEY,status TEXT,remote_id TEXT,payload_hash TEXT,updated_at TEXT);
CREATE TABLE IF NOT EXISTS r3_records (memory_id TEXT PRIMARY KEY,page_id TEXT UNIQUE,source_key TEXT,authority TEXT,version INTEGER,content_hash TEXT,status TEXT);
CREATE TABLE IF NOT EXISTS r3_mirrors (memory_id TEXT PRIMARY KEY,path TEXT,base_hash TEXT,remote_hash TEXT,edited_time TEXT,status TEXT);
CREATE TABLE IF NOT EXISTS r3_versions (memory_id TEXT,remote_hash TEXT,snapshot_path TEXT,observed_at TEXT,PRIMARY KEY(memory_id,remote_hash));
CREATE TABLE IF NOT EXISTS r3_conflicts (memory_id TEXT,remote_hash TEXT,local_hash TEXT,candidate_path TEXT,status TEXT,PRIMARY KEY(memory_id,remote_hash,local_hash));
'''

def rt(text):return [{'type':'text','text':{'content':text[i:i+1900]}} for i in range(0,len(text),1900)]
def textprop(value):return {'rich_text':rt(value)}
def select(value):return {'select':{'name':value}}
def val(page,name):
    p=page['properties'][name];kind=p['type']
    if kind in ('title','rich_text'):return ''.join(x.get('plain_text',x.get('text',{}).get('content','')) for x in p[kind])
    if kind=='select':return (p[kind] or {}).get('name')
    return p.get(kind)
def schema():
    out={'Name':{'title':{}},'Memory ID':{'rich_text':{}},'Category':{'rich_text':{}},'Aliases':{'rich_text':{}},'Source':{'url':{}},'Version':{'number':{}},'Content Hash':{'rich_text':{}},'Updated':{'last_edited_time':{}},'Fictional':{'checkbox':{}},'Source Version':{'rich_text':{}},'Authority':{'select':{'options':[{'name':x} for x in ['native_source','registry_master']]}},'Summary Of':{'rich_text':{}}}
    for name,options in [('Priority',['P0','P1','P2']),('Sync Status',['registered','synced','conflict','pending']),('Confirmation',['source_reported','unconfirmed','user_confirmed','fictional'])]:out[name]={'select':{'options':[{'name':x} for x in options]}}
    return out

class Registry:
    def __init__(self,root,api=None):
        self.root=Path(root).resolve();self.work=self.root/'02-Processed/batch10-registry';self.work.mkdir(parents=True,exist_ok=True)
        self.config=json.loads((self.root/'02-Processed/batch9/sync_config.json').read_text());self.state_path=self.work/'registry.json'
        self.state=json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
        self.db=sqlite3.connect(self.root/'04-Index/ledger.sqlite3');self.db.row_factory=sqlite3.Row;self.db.executescript(DDL);self.db.commit()
        self.api=api;self.read=ReadOnlyNotion(api) if api else None
    def save(self):atomic(self.state_path,json.dumps(self.state,ensure_ascii=False,indent=2))
    def identity(self):
        identity=self.read.request('GET','users/me')
        if notion_id(identity.get('bot',{}).get('workspace_id'))!=notion_id(self.config['workspace_id']):raise PermissionError('Wrong workspace')
        self.read.request('GET','pages/'+self.config['root_page_id'])
        # Existing configured guide, bounded read; no history traversal.
        guide=self.root/'02-Processed/batch9/agent_guide_v2.md'
        if not guide.exists():raise PermissionError('Operating guide unavailable')
        return identity
    def op(self,key,status,remote_id=None,payload=None):
        self.db.execute('INSERT OR REPLACE INTO r3_ops VALUES (?,?,?,?,?)',(key,status,remote_id,fingerprint(payload) if payload else None,now()));self.db.commit()
    def query(self,memory_id=None):
        data={'page_size':100}
        if memory_id:data['filter']={'property':'Memory ID','rich_text':{'equals':memory_id}}
        result=[];seen=set()
        while True:
            page=self.read.request('POST','data_sources/'+self.state['data_source_id']+'/query',data);result+=page['results']
            if not page.get('has_more'):return result
            cursor=page.get('next_cursor')
            if not cursor or cursor in seen:raise RuntimeError('Invalid query cursor')
            seen.add(cursor);data['start_cursor']=cursor
    def setup(self):
        self.identity()
        if self.state.get('database_id'):
            result=self.read.request('GET','databases/'+self.state['database_id'])
        else:
            # Reconcile a lost create receipt against direct children, never retry blindly.
            candidates=[x for x in self.read.children(self.config['root_page_id']) if x['type']=='child_database' and x['child_database']['title']==TITLE]
            if len(candidates)>1:raise RuntimeError('Multiple matching databases; refusing ambiguous adoption')
            if candidates:
                result=self.read.request('GET','databases/'+candidates[0]['id'])
                description=''.join(x.get('plain_text',x.get('text',{}).get('content','')) for x in result.get('description',[]))
                if MARKER not in description:raise RuntimeError('Existing database is not this managed registry')
            else:
                pending=self.db.execute("SELECT status FROM r3_ops WHERE op_key='create_database'").fetchone()
                if pending:raise UncertainWrite('Prior database create unresolved; do not create again')
                payload={'parent':{'type':'page_id','page_id':self.config['root_page_id']},'title':rt(TITLE),'description':rt(MARKER+'\n唯一管理登记层。既有原生短记忆保持来源主记录；新记忆可显式指定Registry为主记录。不得双向独立修改事实。Fictional=true仅测试。'),'initial_data_source':{'properties':schema()}}
                self.op('create_database','pending',payload=payload)
                result=self.api.request('POST','databases',payload)
            self.state.update(database_id=result['id'],url=result['url']);self.save()
            self.op('create_database','done',result['id'])
        sources=result.get('data_sources',[])
        if len(sources)!=1:raise RuntimeError('Expected one registry data source')
        self.state['data_source_id']=sources[0]['id'];self.save()
        actual=self.read.request('GET','data_sources/'+self.state['data_source_id'])
        if set(schema())-set(actual['properties']):raise RuntimeError('Registry schema incomplete')
        return self.state
    def create(self,memory_id,properties,body):
        existing=self.query(memory_id)
        if len(existing)>1:raise RuntimeError('Duplicate Memory ID detected')
        if existing:
            p=existing[0]
            if 'Memory ID' not in p.get('properties',{}):p=self.read.request('GET','pages/'+p['id'])
            self.op('create:'+memory_id,'done',p['id']);return p,False
        key='create:'+memory_id
        if self.db.execute('SELECT 1 FROM r3_ops WHERE op_key=?',(key,)).fetchone():raise UncertainWrite('Unresolved page create; no blind retry')
        properties=dict(properties);properties['Memory ID']=textprop(memory_id)
        payload={'parent':{'type':'data_source_id','data_source_id':self.state['data_source_id']},'properties':properties,'children':[{'object':'block','type':'paragraph','paragraph':{'rich_text':rt(body)}}]}
        self.op(key,'pending',payload=payload)
        page=self.api.request('POST','pages',payload);self.op(key,'done',page['id']);return page,True
    def properties(self,title,category,priority,source,version,content_hash,authority,fictional=False,aliases='',source_version=''):
        return {'Name':{'title':rt(title)},'Category':textprop(category),'Priority':select(priority),'Aliases':textprop(aliases),'Source':{'url':source},'Version':{'number':version},'Content Hash':textprop(content_hash),'Sync Status':select('registered'),'Confirmation':select('fictional' if fictional else 'source_reported'),'Fictional':{'checkbox':fictional},'Authority':select(authority),'Source Version':textprop(source_version),'Summary Of':textprop('')}
    def register_existing(self):
        self.identity();count=0;created=0
        for row in self.db.execute("SELECT * FROM i2_records WHERE status='synced' AND provider='notion' ORDER BY record_key").fetchall():
            prior=self.db.execute('SELECT * FROM r3_records WHERE memory_id=?',(row['record_key'],)).fetchone()
            if prior:count+=1;continue
            aliases=[json.loads(x[0]) for x in self.db.execute("SELECT payload FROM i2_facts WHERE record_key=? AND kind='alias' AND active=1",(row['record_key'],))]
            version=self.db.execute('SELECT seq FROM i2_versions WHERE record_key=? AND version_hash=?',(row['record_key'],row['applied_version'])).fetchone()[0]
            source='https://www.notion.so/'+row['external_id']
            props=self.properties(row['title'],row['category'],row['priority'],source,version,row['body_hash'],'native_source',aliases=canonical(aliases),source_version=row['applied_version'])
            body='仅管理登记，不复制短记忆或历史全文。\n唯一记忆ID：'+row['record_key']+'\n内容主记录：原生Memories来源。\n来源：'+source+'\n本地V0.2快照保持不变。更新须先更正主来源，再显式更新派生登记；不得在两库独立改写同一事实。'
            page,new=self.create(row['record_key'],props,body)
            if val(page,'Content Hash')!=row['body_hash'] or val(page,'Authority')!='native_source':raise RuntimeError('Existing registry/source mismatch')
            self.db.execute('INSERT INTO r3_records VALUES (?,?,?,?,?,?,?)',(row['record_key'],page['id'],row['record_key'],'native_source',version,row['body_hash'],'registered'));self.db.commit();count+=1;created+=int(new)
        return {'registered_real':count,'created_this_run':created}
    def snapshot(self,page):
        content=render_blocks(self.read.tree(page['id']))
        after=self.read.request('GET','pages/'+page['id'])
        if page['last_edited_time']!=after['last_edited_time']:raise RuntimeError('Source changed during read; retry')
        return {'page':after,'body':content}
    def mirror(self,snapshot):
        page=snapshot['page'];mid=val(page,'Memory ID');fictional=val(page,'Fictional')
        if not mid:raise ValueError('Missing stable Memory ID')
        serialized=canonical(snapshot)
        if SECRET.search(serialized) or EXTRA_SECRET.search(serialized):raise PermissionError('Credential candidate withheld from local registry mirror')
        digest=fingerprint(snapshot);safe=sha(mid)
        base=self.work/'tests' if fictional else self.root/'03-Memory/01 全局档案/Registry管理'
        path=base/(safe+'.md');text='# '+val(page,'Name')+'\n\n'+('【虚构测试，不进入真实记忆】\n\n' if fictional else '管理层镜像；内容主记录见Authority与Source。\n\n')+'```json\n'+json.dumps(page['properties'],ensure_ascii=False,indent=2)+'\n```\n\n'+snapshot['body']['markdown']+'\n'
        previous=self.db.execute('SELECT * FROM r3_mirrors WHERE memory_id=?',(mid,)).fetchone()
        current=sha(path.read_bytes()) if path.exists() else None
        snap_path=self.work/'versions'/safe/(digest+'.json')
        if not snap_path.exists():atomic(snap_path,canonical(snapshot))
        self.db.execute('INSERT OR IGNORE INTO r3_versions VALUES (?,?,?,?)',(mid,digest,str(snap_path),now()))
        if previous and current==sha(text):
            self.db.execute("UPDATE r3_mirrors SET base_hash=?,remote_hash=?,edited_time=?,status='synced' WHERE memory_id=?",(current,digest,page['last_edited_time'],mid));self.db.commit();return 'unchanged'
        if (previous and current!=previous['base_hash']) or (not previous and current is not None):
            candidate=self.work/'conflicts'/(safe+'-'+digest+'.md');atomic(candidate,text)
            self.db.execute('INSERT OR REPLACE INTO r3_conflicts VALUES (?,?,?,?,?)',(mid,digest,current or 'missing',str(candidate),'open'))
            if previous:self.db.execute("UPDATE r3_mirrors SET status='conflict' WHERE memory_id=?",(mid,))
            self.db.commit();return 'conflict'
        if not previous or previous['remote_hash']!=digest:atomic(path,text)
        self.db.execute('INSERT OR REPLACE INTO r3_mirrors VALUES (?,?,?,?,?,?)',(mid,str(path),sha(text),digest,page['last_edited_time'],'synced'));self.db.commit();return 'synced'
    def sync(self):
        results={}
        for page in self.query():
            # The current query response can project title only. Hydrate changed rows only.
            if 'Memory ID' not in page.get('properties',{}):
                mapped=self.db.execute('SELECT memory_id FROM r3_records WHERE page_id=?',(page['id'],)).fetchone()
                if not mapped:
                    op=self.db.execute('SELECT remote_id FROM r3_ops WHERE op_key=?',('create:'+TEST_ID,)).fetchone()
                    mapped=(TEST_ID,) if op and op['remote_id']==page['id'] else None
                prior=self.db.execute('SELECT * FROM r3_mirrors WHERE memory_id=?',(mapped[0],)).fetchone() if mapped else None
                if prior and prior['edited_time']==page['last_edited_time']:
                    p=Path(prior['path']);results[mapped[0]]='unchanged' if p.exists() and sha(p.read_bytes())==prior['base_hash'] else 'local_modified';continue
                page=self.read.request('GET','pages/'+page['id'])
            mid=val(page,'Memory ID')
            known=self.db.execute('SELECT 1 FROM r3_records WHERE memory_id=?',(mid,)).fetchone()
            if not known and not (mid==TEST_ID and val(page,'Fictional')):
                results[mid or page['id']]='pending_scope_and_policy_review';continue
            old=self.db.execute('SELECT * FROM r3_mirrors WHERE memory_id=?',(mid,)).fetchone()
            if old and old['edited_time']==page['last_edited_time']:
                p=Path(old['path']);results[mid]='unchanged' if p.exists() and sha(p.read_bytes())==old['base_hash'] else 'local_modified';continue
            results[mid]=self.mirror(self.snapshot(page))
        atomic(self.work/'last_sync.json',canonical(results));return results
    def test(self):
        prior=self.work/'live_test.json'
        if prior.exists() and json.loads(prior.read_text()).get('passed'):return json.loads(prior.read_text())
        self.identity();body='【虚构测试】蓝星样本仅用于同步验证，无真实人物或事件。'
        props=self.properties('【虚构测试】Registry V0.3闭环','测试隔离','P2',None,1,sha(body),'registry_master',True)
        page,created=self.create(TEST_ID,props,body);snap=self.snapshot(page);initial=self.mirror(snap)
        again,new=self.create(TEST_ID,props,body)
        assert not new and again['id']==page['id']
        # Scoped property update: never touch native Memories or historical pages.
        self.op('test_update','pending',page['id'])
        updated=self.api.request('PATCH','pages/'+page['id'],{'properties':{'Version':{'number':2},'Sync Status':select('synced')}})
        assert val(updated,'Version')==2;self.op('test_update','done',page['id'])
        current=self.snapshot(updated);assert self.mirror(current) in ('synced','unchanged')
        local=Path(self.db.execute('SELECT path FROM r3_mirrors WHERE memory_id=?',(TEST_ID,)).fetchone()[0]);original=local.read_bytes()
        try:
            local.write_bytes(original+b'\nLOCAL FICTIONAL CONFLICT\n')
            updated=self.api.request('PATCH','pages/'+page['id'],{'properties':{'Version':{'number':3}}})
            assert self.mirror(self.snapshot(updated))=='conflict'
            assert local.read_bytes().endswith(b'LOCAL FICTIONAL CONFLICT\n')
        finally:local.write_bytes(original)
        assert self.mirror(self.snapshot(self.read.request('GET','pages/'+page['id']))) in ('synced','unchanged')
        self.db.execute("UPDATE r3_conflicts SET status='resolved_test_only' WHERE memory_id=?",(TEST_ID,));self.db.commit()
        result={'passed':True,'page_id':page['id'],'created':created,'read':True,'query':True,'write':True,'update':True,'sync':True,'dedup':True,'conflict_preserved_local':True,'test_conflict_resolved':True,'fictional_only':True,'tested_at':now()};atomic(prior,json.dumps(result,indent=2));return result
    def status(self):
        return {'registry':self.state,'registered_real':self.db.execute("SELECT count(*) FROM r3_records WHERE memory_id NOT LIKE 'fictional:%'").fetchone()[0],'mirrors':dict(self.db.execute('SELECT status,count(*) FROM r3_mirrors GROUP BY status')),'open_conflicts':self.db.execute("SELECT count(*) FROM r3_conflicts WHERE status='open'").fetchone()[0]}

