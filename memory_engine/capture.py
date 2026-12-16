"""Explicit V0.4 capture. File inputs only; no background or account-history collection."""
import argparse
import copy
import fcntl
import json
from pathlib import Path
import sqlite3
import subprocess
from .capture_protocol import load_input,prepare
from .incremental_store import atomic,canonical,fingerprint,now,sha,LocalConflict
from .registry import Registry,rt,textprop,select,val
from .notion_parallel import PooledREST
from . import image_policy
from .notion_migrate import UncertainWrite

DDL='''
CREATE TABLE IF NOT EXISTS c4_inputs(memory_id TEXT PRIMARY KEY,revision INTEGER,payload_hash TEXT,manifest TEXT,status TEXT,fictional INTEGER);
CREATE TABLE IF NOT EXISTS c4_versions(memory_id TEXT,revision INTEGER,payload_hash TEXT,manifest TEXT,created_at TEXT,PRIMARY KEY(memory_id,revision));
CREATE TABLE IF NOT EXISTS c4_messages(source_key TEXT,message_hash TEXT,text_hash TEXT,path TEXT,metadata TEXT,PRIMARY KEY(source_key,message_hash));
CREATE TABLE IF NOT EXISTS c4_files(path TEXT PRIMARY KEY,base_hash TEXT,pending_hash TEXT);
CREATE TABLE IF NOT EXISTS c4_entities(namespace TEXT,entity_id TEXT,name TEXT,PRIMARY KEY(namespace,entity_id));
CREATE TABLE IF NOT EXISTS c4_aliases(namespace TEXT,entity_id TEXT,alias TEXT,scope TEXT,evidence TEXT,PRIMARY KEY(namespace,entity_id,alias,scope));
CREATE TABLE IF NOT EXISTS c4_claims(namespace TEXT,claim_id TEXT,entity_id TEXT,predicate TEXT,value TEXT,kind TEXT,context TEXT,evidence TEXT,status TEXT,memory_id TEXT,PRIMARY KEY(namespace,claim_id));
CREATE TABLE IF NOT EXISTS c4_current(namespace TEXT,entity_id TEXT,predicate TEXT,context TEXT,claim_id TEXT,PRIMARY KEY(namespace,entity_id,predicate,context));
CREATE TABLE IF NOT EXISTS c4_image_policy(occurrence_id TEXT PRIMARY KEY,policy_hash TEXT,decision TEXT,reason TEXT);
CREATE TABLE IF NOT EXISTS c4_topics(memory_id TEXT,kind TEXT,target TEXT,PRIMARY KEY(memory_id,kind,target));
CREATE TABLE IF NOT EXISTS c4_publications(memory_id TEXT PRIMARY KEY,page_id TEXT,revision INTEGER,body_signature TEXT,property_signature TEXT,status TEXT);
CREATE TABLE IF NOT EXISTS c4_conflicts(id TEXT PRIMARY KEY,memory_id TEXT,reason TEXT,candidate TEXT,created_at TEXT);
'''

def namespace(env):return 'fictional' if env['fictional'] else 'real'
def message_source(env,m):return canonical([env['source']['platform'],env['source']['conversation_id'],m['id'],env['fictional']])
def properties_plain(page,names):return {name:val(page,name) for name in names}
def desired_plain(props):
    result={}
    for k,v in props.items():
        if 'rich_text' in v:result[k]=''.join(x['text']['content'] for x in v['rich_text'])
        elif 'title' in v:result[k]=''.join(x['text']['content'] for x in v['title'])
        elif 'select' in v:result[k]=v['select']['name']
        else:result[k]=next(iter(v.values()))
    return result

class CaptureStore:
    def __init__(self,root):
        self.root=Path(root).resolve();self.work=self.root/'02-Processed/batch11-capture';self.work.mkdir(parents=True,exist_ok=True)
        (self.root/'04-Index').mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.root/'04-Index/ledger.sqlite3',timeout=30);self.db.row_factory=sqlite3.Row;self.db.executescript(DDL);self.db.commit()
    def close(self):self.db.close()
    def write(self,path,text):
        path=Path(path);current=sha(path.read_bytes()) if path.exists() else None;wanted=sha(text)
        row=self.db.execute('SELECT * FROM c4_files WHERE path=?',(str(path),)).fetchone()
        if current!=wanted:
            if row and current not in (row['base_hash'],row['pending_hash']):raise LocalConflict(path,'local_modified_or_deleted')
            if not row and current is not None:raise LocalConflict(path,'unmanaged_file')
            self.db.execute('INSERT OR REPLACE INTO c4_files VALUES (?,?,?)',(str(path),row['base_hash'] if row else None,wanted));self.db.commit();atomic(path,text)
        self.db.execute('INSERT OR REPLACE INTO c4_files VALUES (?,?,NULL)',(str(path),wanted));self.db.commit()
    def conflict(self,mid,reason,candidate):
        ident=fingerprint([mid,reason,candidate]);path=self.work/'conflicts'/(ident+'.json');atomic(path,canonical(candidate))
        self.db.execute('INSERT OR IGNORE INTO c4_conflicts VALUES (?,?,?,?,?)',(ident,mid,reason,str(path),now()));self.db.commit()
        return {'memory_id':mid,'status':'conflict','reason':reason}
    def existing(self,mid):
        row=self.db.execute('SELECT * FROM c4_inputs WHERE memory_id=?',(mid,)).fetchone()
        return row,json.loads(Path(row['manifest']).read_text()) if row else None
    def preflight_semantics(self,env):
        ns=namespace(env);claims={c['id']:c for c in env['claims']}
        if len(claims)!=len(env['claims']):raise ValueError('Duplicate claim ID')
        for c in env['claims']:
            old=self.db.execute('SELECT evidence FROM c4_claims WHERE namespace=? AND claim_id=?',(ns,c['id'])).fetchone()
            if old and old['evidence']!=canonical(c):raise ValueError('Claim ID is immutable; submit a new correction ID')
            if c['kind']=='correction':
                target=claims.get(c['supersedes'])
                if not target:
                    row=self.db.execute('SELECT evidence FROM c4_claims WHERE namespace=? AND claim_id=?',(ns,c['supersedes'])).fetchone();target=json.loads(row[0]) if row else None
                if not target or target['entity_id']!=c['entity_id'] or target['predicate']!=c['predicate']:raise ValueError('Correction target absent or belongs to different entity/predicate')
                if target.get('context','conversation')!=c.get('context','conversation'):raise ValueError('Correction context mismatch')
        for e in env['entities']:
            old=self.db.execute('SELECT name FROM c4_entities WHERE namespace=? AND entity_id=?',(ns,e['id'])).fetchone()
            if old and old[0]!=e['name']:raise ValueError('Entity ID name conflict; explicit identity review required')
    def apply(self,data,allow_real=False):
        env=prepare(data)
        rules=self.root/'policy.json'
        if rules.exists():
            cfg=json.loads(rules.read_text())
            user=' '.join(m.get('text','') for m in env['messages'] if m['role']=='user')
            if any(x and x in user for x in cfg['exclude_terms']):raise PermissionError('Excluded input')
            if any(x and x in user for x in cfg['priority_people']+cfg['priority_projects']):env['priority']='P0'
            elif not data.get('priority'):env['priority']=cfg['default_priority']
            env['payload_hash']=fingerprint({k:v for k,v in env.items() if k!='payload_hash'})
        if not env['fictional'] and not allow_real:raise PermissionError('Real local capture requires explicit --authorize-local-real; never auto-collect')
        mid=env['memory_id'];old,previous=self.existing(mid)
        if old and env['revision']<=old['revision']:
            if env['revision']==old['revision'] and env['payload_hash']==old['payload_hash']:
                for m in previous['messages']:
                    if m.get('text_path') and (not Path(m['text_path']).exists() or sha(Path(m['text_path']).read_bytes())!=m['content_hash']):return self.conflict(mid,'local_evidence_modified',{'message_id':m['id']})
                idx=Path(previous['index_path']);base=self.db.execute('SELECT base_hash FROM c4_files WHERE path=?',(str(idx),)).fetchone()
                if not idx.exists() or not base or sha(idx.read_bytes())!=base[0]:return self.conflict(mid,'local_index_modified',{'revision':env['revision']})
                return {'memory_id':mid,'status':'unchanged','revision':old['revision']}
            return self.conflict(mid,'stale_or_reused_revision',{'revision':env['revision'],'payload_hash':env['payload_hash']})
        self.preflight_semantics(env)
        base=self.work/'tests'/sha(mid) if env['fictional'] else self.root/'03-Memory'/env['category']/'新增记忆'/sha(mid)
        if previous:
            # Existing evidence must remain readable and locally unmodified before a new revision.
            for m in previous['messages']:
                if m.get('text_path') and (not Path(m['text_path']).exists() or sha(Path(m['text_path']).read_bytes())!=m['content_hash']):
                    return self.conflict(mid,'local_evidence_modified',{'message_id':m['id'],'revision':env['revision']})
        manifest=copy.deepcopy(env)
        try:
            for image in manifest['images']:
                self.db.execute('INSERT OR REPLACE INTO c4_image_policy VALUES (?,?,?,?)',(image['occurrence_id'],image['policy_hash'],image['decision'],'explicit_scoped_input_review'))
            self.db.commit()
            for m in manifest['messages']:
                if 'text' in m:
                    text=m.pop('text');path=(self.work/'test_blobs' if env['fictional'] else self.root/'03-Memory/01 全局档案/新增记忆原文')/(sha(text)+'.txt')
                    self.write(path,text);m['text_path']=str(path)
                    metadata=copy.deepcopy(m);mh=fingerprint(metadata)
                    self.db.execute('INSERT OR IGNORE INTO c4_messages VALUES (?,?,?,?,?)',(message_source(env,m),mh,m['content_hash'],str(path),canonical(metadata)))
                else:m['text_path']=None
            self.db.commit()
            # Incremental messages are additive; omitted known messages remain in evidence context.
            if previous:
                incoming={m['id']:m for m in manifest['messages']};oldids={m['id'] for m in previous['messages']}
                manifest['messages']=[incoming.get(m['id'],m) for m in previous['messages']]+[m for m in manifest['messages'] if m['id'] not in oldids]
                incoming_images={i['id'] for i in manifest['images']}
                manifest['images']=[i for i in previous['images'] if i['id'] not in incoming_images]+manifest['images']
                # Keep semantic history in version snapshots; current input supplies new assertions only.
            image_decisions={i['id']:i['decision'] for i in manifest['images']}
            for m in manifest['messages']:
                if m['role']=='assistant' and any(image_decisions.get(ref)!='eligible' for ref in m.get('image_refs',[])):
                    m['text_path']=None;m.pop('summary',None);m['disposition']='excluded_or_pending_image_derivative'
            graph={m['id']:m.get('parents',[]) for m in manifest['messages']};visiting=set();done=set()
            def visit(node):
                if node in visiting:raise ValueError('Cyclic merged branch graph')
                if node in done or node not in graph:return
                visiting.add(node)
                for parent in graph[node]:visit(parent)
                visiting.remove(node);done.add(node)
            for node in graph:visit(node)
            for m in manifest['messages']:
                for parent in m.get('parents',[]):
                    if parent not in {x['id'] for x in manifest['messages']}:manifest['issues'].append('missing_parent:'+parent)
            index=base/'INDEX.md';manifest['index_path']=str(index)
            version_path=self.work/'versions'/sha(mid)/(str(env['revision'])+'.json')
            content=canonical(manifest)
            if version_path.exists() and version_path.read_text()!=content:return self.conflict(mid,'version_manifest_collision',{'revision':env['revision']})
            if not version_path.exists():atomic(version_path,content)
            lines=['# '+('【虚构测试】' if env['fictional'] else '')+env['title'],'', 'Memory ID: '+mid,'优先级：'+env['priority']+'；分类：'+env['category'],'版本：'+str(env['revision'])+'；内容主来源：发布前本地候选，发布后Registry主记录；原始证据不可变。','', '## 原文与分支证据','', '以下为来源提供的节点顺序，不将不同分支拼成连续对话。','']
            for m in manifest['messages']:
                entry='- '+m['id']+' · '+m['role']+' · '+str(m['time'])+' · parents='+canonical(m.get('parents',[]))+' · branch='+str(m.get('branch_id','unknown'))
                if m.get('text_path'):entry+=' · [逐字原文](<'+__import__('os').path.relpath(m['text_path'],index.parent)+'>)'
                else:entry+=' · '+m['disposition']
                lines.append(entry)
            lines+=['','## 图片文字化','']
            for im in manifest['images']:
                if im['decision']!='eligible':continue
                image_policy.require_export_context(self.db,im['occurrence_id'],'markdown')
                lines+=['- '+im['id']+' · '+canonical({k:v for k,v in im.items() if k not in ('policy_hash','occurrence_id')})]
            lines+=['','## 事实、分析与纠错（来源陈述，非自动事实认证）','']+[canonical(c) for c in manifest['claims']]
            lines+=['','## 专题关联','',canonical({'entities':manifest['entities'],'projects':manifest['projects'],'topics':manifest['topics'],'related_memory_ids':manifest['related_memory_ids']}),'','## 待核实','']+manifest['issues']
            self.write(index,'\n'.join(lines)+'\n')
        except LocalConflict as exc:return self.conflict(mid,exc.reason,{'path':exc.path,'revision':env['revision']})
        ns=namespace(env)
        for e in env['entities']:
            self.db.execute('INSERT OR IGNORE INTO c4_entities VALUES (?,?,?)',(ns,e['id'],e['name']))
            for a in e['aliases']:
                scope='global' if a['scope']=='global' else env['scope']
                self.db.execute('INSERT OR IGNORE INTO c4_aliases VALUES (?,?,?,?,?)',(ns,e['id'],a['alias'],scope,canonical(a)))
        for c in env['claims']:
            if self.db.execute('SELECT 1 FROM c4_claims WHERE namespace=? AND claim_id=?',(ns,c['id'])).fetchone():continue
            context='global' if c.get('context')=='global' else env['scope']+':'+str(next((m.get('branch_id','unknown') for m in manifest['messages'] if m['id']==c['evidence']['message_id']),'unknown'))
            current=self.db.execute('SELECT claim_id FROM c4_current WHERE namespace=? AND entity_id=? AND predicate=? AND context=?',(ns,c['entity_id'],c['predicate'],context)).fetchone()
            status='analysis_only' if c['kind'] in ('ai_analysis','speculation') else 'current'
            if status=='current' and current:
                if c.get('supersedes')==current['claim_id'] and c['kind']=='correction':self.db.execute("UPDATE c4_claims SET status='superseded' WHERE namespace=? AND claim_id=?",(ns,current['claim_id']))
                else:status='needs_review'
            self.db.execute('INSERT INTO c4_claims VALUES (?,?,?,?,?,?,?,?,?,?)',(ns,c['id'],c['entity_id'],c['predicate'],canonical(c['value']),c['kind'],context,canonical(c),status,mid))
            if status=='current':self.db.execute('INSERT OR REPLACE INTO c4_current VALUES (?,?,?,?,?)',(ns,c['entity_id'],c['predicate'],context,c['id']))
        for kind,targets in [('entity',[e['id'] for e in env['entities']]),('project',env['projects']),('topic',env['topics']),('memory',env['related_memory_ids'])]:
            for target in targets:self.db.execute('INSERT OR IGNORE INTO c4_topics VALUES (?,?,?)',(mid,kind,str(target)))
        self.db.execute('INSERT INTO c4_versions VALUES (?,?,?,?,?)',(mid,env['revision'],env['payload_hash'],str(version_path),now()))
        self.db.execute('INSERT OR REPLACE INTO c4_inputs VALUES (?,?,?,?,?,?)',(mid,env['revision'],env['payload_hash'],str(version_path),'local_ready',int(env['fictional'])));self.db.commit()
        return {'memory_id':mid,'status':'local_ready','revision':env['revision'],'issues':manifest['issues'],'retained_user_messages':sum(m['role']=='user' and bool(m['text_path']) for m in manifest['messages'])}
    def resolve_alias(self,alias,fictional=True,scope=None):
        rows=self.db.execute("SELECT DISTINCT entity_id FROM c4_aliases WHERE namespace=? AND alias=? AND (scope='global' OR scope=?)",('fictional' if fictional else 'real',alias,scope or '')).fetchall()
        return {'status':'resolved' if len(rows)==1 else 'ambiguous' if rows else 'unknown','entity_ids':[r[0] for r in rows]}
    def revision_text(self,env,previous=None):
        old={m['id']:m for m in previous['messages']} if previous else {}
        pieces=['[memory-engine:'+env['memory_id']+':revision:'+str(env['revision'])+']',('【虚构测试】' if env['fictional'] else '')+env['title']+'\n类别：'+env['category']+'；优先级：'+env['priority']+'\n来源：'+canonical(env['source'])]
        quoted={ref for m in env['messages'] for ref in m.get('quoted_ai_ids',[])}
        prior_quoted={ref for m in previous['messages'] for ref in m.get('quoted_ai_ids',[])} if previous else set()
        for m in env['messages']:
            expand=bool(previous and previous['priority']=='P2' and m['role']=='assistant' and not m.get('image_refs') and (m['id'] in quoted-prior_quoted or env['priority']!='P2'))
            if not m.get('text_path') or (m['id'] in old and m['content_hash']==old[m['id']]['content_hash'] and not expand):continue
            for ref in m.get('image_refs',[]):
                im=next(i for i in env['images'] if i['id']==ref)
                if m['role']=='assistant':image_policy.require_export_context(self.db,im['occurrence_id'],'notion')
            text=Path(m['text_path']).read_bytes().decode('utf-8')
            if sha(text)!=m['content_hash']:raise PermissionError('Local evidence hash changed')
            label='用户原文' if m['role']=='user' else '可见AI原文/历史分析'
            if m['role']=='assistant' and env['priority']=='P2' and not m.get('image_refs') and not any(m['id'] in x.get('quoted_ai_ids',[]) for x in env['messages']):
                text=m.get('summary',{}).get('text') or text.split('\n\n')[0]
                label='提交的AI摘要，非原文' if m.get('summary') else '程序首段摘录，非语义摘要；完整AI原文在本地证据层'
            provenance='\n源消息ID：'+canonical(m.get('source_message_ids',[]))+'；源轮次：'+str(m.get('source_turn_id','未提供'))+'；关系说明：'+str(m.get('relationship_status','按来源字段')) if m.get('source_message_ids') else ''
            pieces.append(label+'\n消息ID：'+m['id']+provenance+'\n时间：'+str(m['time'])+'\n父节点：'+canonical(m.get('parents',[]))+'\n分支：'+str(m.get('branch_id','unknown'))+'\n'+text)
        prior_images={x['id']:x for x in previous['images']} if previous else {}
        for im in env['images']:
            if im['decision']!='eligible' or prior_images.get(im['id'])==im:continue
            image_policy.require_export_context(self.db,im['occurrence_id'],'notion')
            pieces.append('图片文字化（AI提取不等于直接转写）\n'+canonical(im))
        pieces+=['事实/分析/推测/纠错标签及证据\n'+canonical(env['claims']),'人物与专题关联\n'+canonical({'entities':env['entities'],'projects':env['projects'],'topics':env['topics'],'related':env['related_memory_ids']}),'待核实\n'+canonical(env['issues'])]
        return [part[i:i+1800] for part in pieces for i in range(0,len(part),1800)]
    def publish(self,mid,api,allow_real=False):
        row,env=self.existing(mid)
        if not row:raise ValueError('Unknown memory_id')
        if not env['fictional'] and not allow_real:raise PermissionError('Real Registry publication needs separate explicit --authorize-registry-real')
        registry=Registry(self.root,api)
        try:
            registry.identity()
            prev=self.db.execute('SELECT * FROM c4_publications WHERE memory_id=?',(mid,)).fetchone()
            if prev and prev['revision']==env['revision'] and prev['status']=='published':return {'memory_id':mid,'status':'unchanged','page_id':prev['page_id']}
            oldenv=None
            if prev:
                v=self.db.execute('SELECT manifest FROM c4_versions WHERE memory_id=? AND revision=?',(mid,prev['revision'])).fetchone();oldenv=json.loads(Path(v[0]).read_text()) if v else None
            if oldenv:
                decisions={im['id']:im['decision'] for im in env['images']}
                if any(im['decision']=='eligible' and decisions.get(im['id'])!='eligible' for im in oldenv['images']):
                    return self.conflict(mid,'policy_change_requires_targeted_remote_withdrawal',{'revision':env['revision']})
            props=registry.properties(('【虚构测试】' if env['fictional'] else '')+env['title'],env['category'],env['priority'],env['source'].get('url'),env['revision'],env['payload_hash'],'registry_master',env['fictional'],aliases=canonical(env['entities']),source_version=str(env['revision']))
            props['Sync Status']=select('synced');props['Confirmation']=select('fictional' if env['fictional'] else 'source_reported')
            header='【虚构测试】独立采集闭环；不是个人真实记忆。' if env['fictional'] else '新增记忆唯一内容主记录；本地保留不可变原文证据。'
            page,_=registry.create(mid,props,header);page=registry.read.request('GET','pages/'+page['id'])
            blocks=registry.read.tree(page['id'])
            def blocktexts(items):
                if any(b['type']!='paragraph' or b.get('has_children') for b in items):raise ValueError('Remote structure changed; preserve it')
                return [''.join(t.get('plain_text',t.get('text',{}).get('content','')) for t in b['paragraph']['rich_text']) for b in items]
            actual=blocktexts(blocks);plan_path=self.work/'publish_plans'/sha(mid)/(str(env['revision'])+'.json')
            if plan_path.exists():plan=json.loads(plan_path.read_text())
            else:
                if prev and (fingerprint(actual)!=prev['body_signature'] or fingerprint(properties_plain(page,props))!=prev['property_signature']):return self.conflict(mid,'remote_modified',{'revision':env['revision']})
                if not prev and (actual!=[header] or properties_plain(page,props)!=desired_plain(props)):return self.conflict(mid,'unexpected_existing_registry_content',{'page_id':page['id']})
                plan={'base':actual,'expected':actual+self.revision_text(env,oldenv),'before_properties':properties_plain(page,props),'desired_properties':desired_plain(props),'page_id':page['id']};atomic(plan_path,canonical(plan))
            if actual!=plan['expected'][:len(actual)]:return self.conflict(mid,'remote_content_diverged_from_pending_plan',{'revision':env['revision']})
            while len(actual)<len(plan['expected']):
                chunk=plan['expected'][len(actual):len(actual)+60];key='c4append:'+sha(mid)+':'+str(env['revision'])+':'+str(len(actual))
                op=registry.db.execute('SELECT * FROM r3_ops WHERE op_key=?',(key,)).fetchone()
                if op:raise UncertainWrite('Unresolved append has no visible receipt; no blind resend')
                registry.op(key,'pending',page['id'],chunk)
                api.request('PATCH','blocks/'+page['id']+'/children',{'children':[{'object':'block','type':'paragraph','paragraph':{'rich_text':rt(x)}} for x in chunk]})
                registry.op(key,'done',page['id']);actual+=chunk
            remote=blocktexts(registry.read.tree(page['id']))
            if remote!=plan['expected']:return self.conflict(mid,'writeback_text_mismatch',{'revision':env['revision']})
            fresh=registry.read.request('GET','pages/'+page['id']);current=properties_plain(fresh,props)
            if current not in (plan['before_properties'],plan['desired_properties']):return self.conflict(mid,'remote_properties_changed',{'revision':env['revision']})
            if current!=plan['desired_properties']:api.request('PATCH','pages/'+page['id'],{'properties':props})
            verified=registry.read.request('GET','pages/'+page['id'])
            if properties_plain(verified,props)!=plan['desired_properties']:raise RuntimeError('Registry property verification mismatch')
            self.db.execute('INSERT OR REPLACE INTO c4_publications VALUES (?,?,?,?,?,?)',(mid,page['id'],env['revision'],fingerprint(remote),fingerprint(properties_plain(verified,props)),'published'))
            self.db.execute("UPDATE c4_inputs SET status='published' WHERE memory_id=?",(mid,));self.db.commit()
            registry.db.execute('INSERT OR REPLACE INTO r3_records VALUES (?,?,?,?,?,?,?)',(mid,page['id'],mid,'registry_master',env['revision'],env['payload_hash'],'synced'));registry.db.commit()
            return {'memory_id':mid,'status':'published','revision':env['revision'],'page_id':page['id'],'url':'https://www.notion.so/'+page['id'].replace('-',''),'blocks_verified':len(remote)}
        finally:registry.db.close()
    def status(self):return {'inputs':dict(self.db.execute('SELECT status,count(*) FROM c4_inputs GROUP BY status')),'versions':self.db.execute('SELECT count(*) FROM c4_versions').fetchone()[0],'claims':dict(self.db.execute('SELECT status,count(*) FROM c4_claims GROUP BY status')),'publications':self.db.execute('SELECT count(*) FROM c4_publications').fetchone()[0],'conflicts':self.db.execute('SELECT count(*) FROM c4_conflicts').fetchone()[0]}

