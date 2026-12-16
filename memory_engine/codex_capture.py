"""V0.5 single-thread, staging-only Codex capture. Never starts a service or publishes."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import sqlite3
import uuid
from .incremental_store import atomic,canonical,fingerprint,sha,now,EXTRA_SECRET
from .capture_protocol import validate
from .cli import SECRET

DDL='''
CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY,role TEXT,turn_id TEXT,content_hash TEXT,text_path TEXT,disposition TEXT,time TEXT,order_key TEXT,metadata TEXT);
CREATE TABLE IF NOT EXISTS projections(source_key TEXT PRIMARY KEY,message_id TEXT,transport TEXT,source_id TEXT,content_hash TEXT,metadata TEXT);
CREATE TABLE IF NOT EXISTS versions(message_id TEXT,content_hash TEXT,text_path TEXT,observed_at TEXT,PRIMARY KEY(message_id,content_hash));
CREATE TABLE IF NOT EXISTS checkpoints(source TEXT PRIMARY KEY,state TEXT);
CREATE TABLE IF NOT EXISTS mcp_files(path TEXT PRIMARY KEY,content_hash TEXT);
CREATE TABLE IF NOT EXISTS turns(turn_id TEXT PRIMARY KEY,metadata TEXT);
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,started_at TEXT,ended_at TEXT,summary TEXT);
CREATE TABLE IF NOT EXISTS notices(id TEXT PRIMARY KEY,kind TEXT,metadata TEXT);
'''

def protected(text):return bool(SECRET.search(text) or EXTRA_SECRET.search(text))
def timestamp(raw):
    if isinstance(raw,(int,float)):
        try:return datetime.fromtimestamp(raw,timezone.utc).isoformat()
        except (ValueError,OverflowError,OSError):return None
    return raw if isinstance(raw,str) else None

def content_from_item(item):
    if item['type']=='userMessage':return [p.get('text','') for p in item.get('content',[]) if p.get('type')=='text']
    if item['type']=='agentMessage' and item.get('phase') in (None,'commentary','final','final_answer'):return [item.get('text','')]
    return []

def project_mcp_page(data,thread_id,overflow_turn_id=None):
    """Provider callback boundary: filter before persisting or passing data to an LLM."""
    if data.get('thread',{}).get('id',thread_id)!=thread_id:raise PermissionError('MCP response belongs to another thread')
    turns=data.get('turns',[]) if overflow_turn_id is None else [{'id':overflow_turn_id,'items':data.get('items',[]),'nextItemCursor':data.get('nextItemCursor') or data.get('page',{}).get('nextCursor')}]
    clean=[]
    for turn in turns:
        items=[];counts=Counter()
        for item in turn.get('items',[]):
            counts[item['type']]+=1
            if item['type'] not in ('userMessage','agentMessage'):continue
            if item['type']=='agentMessage' and item.get('phase') not in (None,'commentary','final','final_answer'):continue
            parts=content_from_item(item);secret=protected(''.join(parts))
            items.append({'id':item['id'],'type':item['type'],'phase':item.get('phase'),'text_parts':[] if secret else parts,'disposition':'credential_candidate' if secret else 'retained','possibly_truncated':any(len(p)>=20000 for p in parts),'attachment_types':[x.get('type') for x in item.get('content',[]) if x.get('type')!='text']})
        value={k:turn[k] for k in ('id','status','startedAt','completedAt','nextItemCursor') if k in turn};value.update(items=items,item_type_counts=dict(counts));clean.append(value)
    return {'schema_version':'codex-mcp-page-v1','thread_id':thread_id,'page':data.get('page',{}),'turns':clean}

def collect_mcp_pages(read_thread,thread_id,directory,max_requests=100):
    """Injected read_thread callback; no server, background job, or global thread/list call.

    Callback receives the same kwargs as the existing desktop read_thread tool and
    returns its decoded JSON object. Only the caller's pre-authorized thread is used.
    """
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True);cp=directory/'checkpoint.json'
    state=json.loads(cp.read_text()) if cp.exists() else {'thread_id':thread_id,'next_turn_cursor':None,'item_queue':[],'pages':0,'complete':False}
    if state['thread_id']!=thread_id:raise PermissionError('MCP capture checkpoint scope mismatch')
    if state['complete']:return state
    seen=set()
    for _ in range(max_requests):
        pending=state['item_queue'][0] if state['item_queue'] else None
        request={'threadId':thread_id,'includeOutputs':False,'turnLimit':5,'itemLimit':100,'maxOutputCharsPerItem':20000}
        if pending:request['itemCursor']=pending['cursor']
        elif state['next_turn_cursor']:request['cursor']=state['next_turn_cursor']
        signature=fingerprint(request)
        if signature in seen:raise RuntimeError('Repeated MCP pagination cursor')
        seen.add(signature);data=read_thread(**request);clean=project_mcp_page(data,thread_id,pending['turn_id'] if pending else None)
        atomic(directory/('page-%05d.json'%(state['pages']+1)),canonical(clean))
        if pending:
            state['item_queue'].pop(0)
            nxt=clean['turns'][0].get('nextItemCursor')
            if nxt:state['item_queue'].append({'turn_id':pending['turn_id'],'cursor':nxt})
        else:
            page=data.get('page',{});state['next_turn_cursor']=page.get('nextCursor') if page.get('hasMore') else None
            if page.get('hasMore') and not state['next_turn_cursor']:raise ValueError('Missing MCP continuation cursor')
            for turn in clean['turns']:
                if turn.get('nextItemCursor'):state['item_queue'].append({'turn_id':turn['id'],'cursor':turn['nextItemCursor']})
        state['pages']+=1;state['complete']=not state['next_turn_cursor'] and not state['item_queue'];atomic(cp,canonical(state))
        if state['complete']:return state
    return state

class CodexCapture:
    def __init__(self,root,thread_id):
        self.root=Path(root).resolve();self.work=self.root/'02-Processed/batch12-codex-capture'
        self.scope=json.loads((self.work/'scope.json').read_text())
        if thread_id!=self.scope['thread_id']:raise PermissionError('Only the explicitly authorized current thread may be captured')
        self.tid=thread_id
        self.db=sqlite3.connect(self.root/'04-Index/codex_capture_v05.sqlite3');self.db.row_factory=sqlite3.Row;self.db.executescript(DDL)
        if 'decoder' not in {x[1] for x in self.db.execute('PRAGMA table_info(mcp_files)')}:self.db.execute('ALTER TABLE mcp_files ADD COLUMN decoder INTEGER DEFAULT 1')
        self.db.commit()
        self.counts=Counter();self.notices=Counter()
    def close(self):self.db.close()
    def notice(self,kind,meta):
        self.db.execute('INSERT OR IGNORE INTO notices VALUES (?,?,?)',(fingerprint([kind,meta]),kind,canonical(meta)));self.notices[kind]+=1
    def put(self,transport,source_id,turn_id,role,text,meta,disposition='retained'):
        if role not in ('user','assistant'):raise ValueError('Only visible user/assistant projections supported')
        if not source_id:raise ValueError('Missing source ID; refuse invented native ID')
        # No raw credential text, environment injection or internal analysis is persisted.
        if text is not None and protected(text):disposition='credential_candidate';text=None
        if text is not None and (text.startswith('<environment_context>') or text.startswith('# AGENTS.md instructions') or text.startswith('<user_instructions>')):
            self.notice('injected_context',{'transport':transport,'source_id':source_id});return
        if disposition!='retained':text=None
        digest=sha(text) if text is not None else sha('withheld:'+disposition+':'+transport+':'+source_id)
        source_key=canonical([self.tid,transport,turn_id,source_id])
        previous=self.db.execute('SELECT * FROM projections WHERE source_key=?',(source_key,)).fetchone()
        if previous and previous['content_hash']==digest:
            self.counts['unchanged_projections']+=1;return
        logical=None
        if previous:logical=previous['message_id']
        elif text is not None:
            # Match independent source views only, within the same turn and role.
            candidates=self.db.execute('SELECT DISTINCT m.id FROM messages m JOIN projections p ON p.message_id=m.id WHERE m.turn_id=? AND m.role=? AND m.content_hash=? AND p.transport!=?',(turn_id,role,digest,transport)).fetchall()
            if len(candidates)==1:
                candidate=candidates[0][0]
                same=self.db.execute('SELECT 1 FROM projections WHERE message_id=? AND transport=?',(candidate,transport)).fetchone()
                if not same:logical=candidate;self.counts['cross_view_matches']+=1
            elif len(candidates)>1:self.notice('ambiguous_cross_view_match',{'source_id':source_id,'turn_id':turn_id})
        if logical is None:logical='capture:'+sha(source_key)[:32]
        old=self.db.execute('SELECT * FROM messages WHERE id=?',(logical,)).fetchone()
        path=None
        if text is not None:
            path=self.work/'text'/ (digest+'.txt')
            if path.exists() and path.read_bytes()!=text.encode('utf-8'):raise RuntimeError('Local capture evidence changed; no overwrite')
            if not path.exists():atomic(path,text)
            if path.read_bytes()!=text.encode('utf-8'):raise RuntimeError('Text preservation mismatch')
            self.counts['exact_projection_checks']+=1
        current_meta=json.loads(old['metadata']) if old else {}
        current_meta[transport]=meta
        source_time=meta.get('message_time') or (old['time'] if old else None)
        order=meta.get('order_key') or (json.loads(old['order_key']) if old else [0,0,0])
        if old and not meta.get('order_key'):order=json.loads(old['order_key'])
        self.db.execute('INSERT OR REPLACE INTO messages VALUES (?,?,?,?,?,?,?,?,?)',(logical,role,turn_id,digest,str(path) if path else None,disposition,source_time,canonical(order),canonical(current_meta)))
        self.db.execute('INSERT OR REPLACE INTO projections VALUES (?,?,?,?,?,?)',(source_key,logical,transport,source_id,digest,canonical(meta)))
        self.db.execute('INSERT OR IGNORE INTO versions VALUES (?,?,?,?)',(logical,digest,str(path) if path else None,now()))
        self.counts['added_messages' if not old else 'changed_messages' if old['content_hash']!=digest else 'enriched_messages']+=1
    def mcp(self,directory):
        directory=Path(directory).resolve()
        if self.work not in directory.parents:raise PermissionError('MCP snapshots must be in the authorized staging directory')
        first=self.db.execute("SELECT state FROM checkpoints WHERE source='mcp_first_directory'").fetchone()
        if not first:
            self.db.execute('INSERT INTO checkpoints VALUES (?,?)',('mcp_first_directory',canonical(str(directory))));self.db.commit()
        initial=not first or json.loads(first[0])==str(directory)
        turn_positions={};segment_counts=Counter()
        for path in sorted(directory.glob('page-*.json')):
            data_bytes=path.read_bytes();signature=sha(data_bytes);data=json.loads(data_bytes)
            if data.get('thread_id')!=self.tid:raise PermissionError('MCP page targets another thread')
            for turn in data['turns']:
                turn_positions.setdefault(turn['id'],len(turn_positions))
                segment_counts[turn['id']]+=1
            done=self.db.execute('SELECT content_hash,decoder FROM mcp_files WHERE path=?',(str(path),)).fetchone()
            if done:
                if done[0]!=signature:raise RuntimeError('An ingested MCP source file changed; submit a new snapshot')
                if done['decoder']>=2:self.counts['mcp_files_skipped']+=1;continue
            for turn in data['turns']:
                prior=self.db.execute('SELECT metadata FROM turns WHERE turn_id=?',(turn['id'],)).fetchone();tm=json.loads(prior[0]) if prior else {}
                if '_display_order' not in tm:
                    ranks=[json.loads(x[0]).get('_display_order',0) for x in self.db.execute('SELECT metadata FROM turns')]
                    tm['_display_order']=-turn_positions[turn['id']] if initial else max(ranks or [-1])+1
                tm.update({k:turn[k] for k in ('status','startedAt','completedAt') if turn.get(k) is not None})
                self.db.execute('INSERT OR REPLACE INTO turns VALUES (?,?)',(turn['id'],canonical(tm)))
                started=tm.get('startedAt');order_time=started if isinstance(started,(int,float)) else 0
                for index,item in enumerate(turn.get('items',[])):
                    if item['type'] not in ('userMessage','agentMessage'):continue
                    if item['type']=='agentMessage' and item.get('phase') not in (None,'commentary','final','final_answer'):
                        self.notice('nonvisible_phase',{'source_id':item['id']});continue
                    parts=item.get('text_parts',[]);text=''.join(parts)
                    disp=item.get('disposition','retained')
                    if item.get('possibly_truncated'):disp='truncated_pending_source'
                    meta={'source_id':item['id'],'source_turn_id':turn['id'],'phase':item.get('phase'),'turn_started_at':tm.get('startedAt'),'turn_completed_at':tm.get('completedAt'),'message_time':None,'message_time_status':'not_exposed_by_mcp','part_lengths':[len(p) for p in parts],'attachment_types':item.get('attachment_types',[]),'order_key':[tm['_display_order'],-segment_counts[turn['id']],index],'parents_status':'not_exposed','source_file':str(path.relative_to(self.root)),'source_page_sha256':signature}
                    self.put('mcp',item['id'],turn['id'],'user' if item['type']=='userMessage' else 'assistant',text if disp=='retained' else None,meta,disp)
                for kind,count in turn.get('item_type_counts',{}).items():
                    if kind not in ('userMessage','agentMessage'):self.notices['mcp_filtered_'+kind]+=count
            self.db.execute('INSERT OR REPLACE INTO mcp_files VALUES (?,?,?)',(str(path),signature,2));self.db.commit();self.counts['mcp_pages_ingested']+=1
        checkpoint=directory/'checkpoint.json'
        if checkpoint.exists():
            cp=json.loads(checkpoint.read_text())
            if cp.get('thread_id')!=self.tid:raise PermissionError('MCP checkpoint scope mismatch')
            self.db.execute('INSERT OR REPLACE INTO checkpoints VALUES (?,?)',('mcp:'+str(directory),canonical(cp)));self.db.commit()
    def journal(self,through_byte=None):
        path=Path(self.scope['rollout_path']).resolve();stat=path.stat()
        if self.tid not in path.name:raise PermissionError('Journal name does not contain authorized thread ID')
        cp=self.db.execute("SELECT state FROM checkpoints WHERE source='journal'").fetchone();state=json.loads(cp[0]) if cp else None
        limit=stat.st_size if through_byte is None else min(stat.st_size,through_byte)
        with path.open('rb') as f:
            first=f.readline();head=json.loads(first)
            if head.get('type')!='session_meta' or head.get('payload',{}).get('id')!=self.tid:raise PermissionError('Journal session metadata mismatch')
            if state:
                if state['inode']!=stat.st_ino or state['device']!=stat.st_dev or stat.st_size<state['offset']:raise RuntimeError('Source replaced or truncated; manual scoped reconciliation required')
                start=max(0,state['offset']-4096);f.seek(start)
                if sha(f.read(state['offset']-start))!=state['anchor_hash']:raise RuntimeError('Previously read journal boundary changed')
                offset=state['offset'];context=state.get('turn_id');last_ordinal=state.get('last_ordinal')
                if state.get('decoder',1)<2:
                    offset=len(first);context=None;last_ordinal=None;self.counts['decoder_upgrade_replay']+=1
            else:offset=len(first);context=None;last_ordinal=None
            if limit<offset:raise ValueError('Requested bound predates checkpoint; no rollback')
            f.seek(offset);start_offset=offset;count=0
            while f.tell()<limit:
                before=f.tell();line=f.readline()
                if not line.endswith(b'\n') or f.tell()>limit:f.seek(before);break
                try:record=json.loads(line)
                except ValueError:
                    self.notice('malformed_jsonl_record',{'byte_offset':before,'sha256':sha(line)});offset=f.tell();continue
                ordinal=record.get('ordinal');q=record.get('payload') or {};typ=record.get('type')
                if typ=='turn_context':context=q.get('turn_id',context)
                if typ=='event_msg' and q.get('type')=='task_started':
                    context=q.get('turn_id',context)
                    if context and not self.db.execute('SELECT 1 FROM turns WHERE turn_id=?',(context,)).fetchone():
                        ranks=[json.loads(x[0]).get('_display_order',0) for x in self.db.execute('SELECT metadata FROM turns')]
                        self.db.execute('INSERT INTO turns VALUES (?,?)',(context,canonical({'startedAt':q.get('started_at'),'_display_order':max(ranks or [-1])+1,'source':'journal_task_started'})))
                if typ=='event_msg' and q.get('type')=='task_started' and context:
                    prior=self.db.execute('SELECT metadata FROM turns WHERE turn_id=?',(context,)).fetchone();tm=json.loads(prior[0]) if prior else {}
                    att=q.get('turn_attribution') or {}
                    tm['source_relationships']={k:att.get(k) for k in ('turn_id','root_turn_id','parent_turn_id','turn_trigger','initiating_agent_path')}
                    self.db.execute('INSERT OR REPLACE INTO turns VALUES (?,?)',(context,canonical(tm)))
                if typ=='response_item' and q.get('type')=='message' and q.get('role') in ('user','assistant'):
                    role=q['role'];phase=q.get('phase');ret=record.get('metadata',{}).get('retained_source',{});pas=q.get('internal_chat_message_metadata_passthrough') or {}
                    if role=='assistant' and phase not in (None,'commentary','final','final_answer'):
                        self.notices['nonvisible_phase']+=1
                    else:
                        parts=[x.get('text','') for x in q.get('content',[]) if x.get('type') in ('input_text','output_text')]
                        attachments=[x.get('type') for x in q.get('content',[]) if x.get('type') not in ('input_text','output_text')]
                        source_id=q.get('id')
                        if not source_id:self.notice('source_message_id_missing',{'ordinal':ordinal})
                        else:
                            turn=pas.get('turn_id') or ret.get('id',{}).get('turn_id') or context or 'unknown'
                            when=timestamp(pas.get('create_time'));meta={'source_id':source_id,'source_turn_id':turn,'phase':phase,'message_time':when,'source_create_time_raw':pas.get('create_time'),'record_timestamp':record.get('timestamp'),'ordinal':ordinal,'history_sequence':record.get('metadata',{}).get('history_sequence'),'retained_source_complete':ret.get('complete'),'part_lengths':[len(x) for x in parts],'attachment_types':attachments,'byte_offset':before,'byte_end':f.tell(),'parents_status':'not_exposed','source_file':str(path)}
                            text=''.join(parts);disp='retained' if ret.get('complete') is not False else 'partial_retained_source'
                            self.put('journal',source_id,turn,role,text,meta,disp)
                elif typ=='compacted':self.notice('compacted_record_present',{'ordinal':ordinal,'timestamp':record.get('timestamp')})
                else:self.notices['journal_filtered_'+str(typ)+':'+str(q.get('type'))]+=1
                offset=f.tell();last_ordinal=ordinal if ordinal is not None else last_ordinal;count+=1
                if count%100==0:self.save_journal_checkpoint(f,path,stat,offset,context,last_ordinal)
            self.save_journal_checkpoint(f,path,stat,offset,context,last_ordinal)
        self.counts['journal_bytes_read']+=offset-start_offset;self.counts['journal_records_read']+=count
        return offset
    def save_journal_checkpoint(self,f,path,stat,offset,turn,ordinal):
        position=f.tell();start=max(0,offset-4096);f.seek(start);anchor=sha(f.read(offset-start));f.seek(position)
        state={'decoder':2,'thread_id':self.tid,'path':str(path),'device':stat.st_dev,'inode':stat.st_ino,'offset':offset,'anchor_hash':anchor,'turn_id':turn,'last_ordinal':ordinal,'observed_at':now()}
        self.db.execute('INSERT OR REPLACE INTO checkpoints VALUES (?,?)',('journal',canonical(state)));self.db.commit()
    def build_preview(self):
        rows=list(self.db.execute('SELECT * FROM messages'));safe=[r for r in rows if r['disposition']=='retained']
        # Turn time and page segment/index reflect exposed display order. Never infer a parent edge.
        def ordering(r):
            meta=json.loads(r['metadata']);m=meta.get('mcp');j=meta.get('journal',{})
            if m:return tuple(m['order_key'])+(r['id'],)
            tr=self.db.execute('SELECT metadata FROM turns WHERE turn_id=?',(r['turn_id'],)).fetchone();t=json.loads(tr[0]) if tr else {}
            return (t.get('_display_order',0),0,j.get('ordinal') or 0,r['id'])
        safe.sort(key=ordering);messages=[];provenance=[]
        for index,r in enumerate(safe):
            text=Path(r['text_path']).read_bytes().decode('utf-8')
            if sha(text)!=r['content_hash']:raise RuntimeError('Staged source text changed')
            refs=[dict(x) for x in self.db.execute('SELECT transport,source_id,metadata FROM projections WHERE message_id=? ORDER BY transport',(r['id'],))]
            for ref in refs:ref['metadata']=json.loads(ref['metadata'])
            messages.append({'id':r['id'],'role':r['role'],'time':r['time'],'text':text,'content_hash':r['content_hash'],'parents':[],'branch_id':None,'source_turn_id':r['turn_id'],'source_order':index,'relationship_status':'parent_and_branch_not_exposed','source_message_ids':[ref['source_id'] for ref in refs]})
            provenance.append({'message_id':r['id'],'source_turn_id':r['turn_id'],'sources':refs,'source_order':index,'text_sha256':r['content_hash']})
        signature=fingerprint([(m['id'],m['content_hash']) for m in messages])
        pstate=self.db.execute("SELECT state FROM checkpoints WHERE source='preview'").fetchone();prior=json.loads(pstate[0]) if pstate else {}
        revision=prior.get('revision',0)+(signature!=prior.get('signature'))
        env={'schema_version':'0.4','input_id':'codex-readonly-'+self.tid,'revision':max(revision,1),'fictional':False,'title':'Codex archive','source':{'platform':'codex','conversation_id':self.tid,'url':None,'capture_provenance':str((self.work/'provenance.json').relative_to(self.root)),'capture_mode':'explicit_single_thread_staging_only'},'category':'04 技术与项目','priority':None,'messages':messages,'images':[],'entities':[],'claims':[],'topics':['Codex'],'projects':[]}
        if messages:validate(env)
        # This does not call V0.4 process/MemoryStore/Registry, nor creates any formal memory index.
        atomic(self.work/'input_v04.json',json.dumps(env,ensure_ascii=False,indent=2));atomic(self.work/'provenance.json',json.dumps(provenance,ensure_ascii=False,indent=2))
        lines=['# 当前Codex会话采集预览（未归档）','', '会话ID：'+self.tid,'此文件仅为02-Processed采集预览。未写入03-Memory或Notion。','顺序来自分页显示顺序；父子/分支未公开，保留未知，不按相邻消息补造。','原文见逐条链接；完整V0.4输入在input_v04.json，来源对照在provenance.json。','']
        for m,r in zip(messages,safe):lines.append('- '+str(m['source_order'])+' · '+m['role']+' · '+str(m['time'] or '消息时间未提供')+' · turn='+r['turn_id']+' · ['+m['id']+'](text/'+r['content_hash']+'.txt)')
        atomic(self.work/'PREVIEW.md','\n'.join(lines)+'\n')
        atomic(self.work/'turn_relationships.json',json.dumps([{'turn_id':r['turn_id'],**json.loads(r['metadata'])} for r in self.db.execute('SELECT * FROM turns')],ensure_ascii=False,indent=2))
        self.db.execute('INSERT OR REPLACE INTO checkpoints VALUES (?,?)',('preview',canonical({'revision':max(revision,1),'signature':signature,'messages':len(messages)})));self.db.commit()
        return self.status()
    def status(self):
        return {'thread_id':self.tid,'messages_by_role':dict(self.db.execute("SELECT role,count(*) FROM messages WHERE disposition='retained' GROUP BY role")),'dispositions':dict(self.db.execute('SELECT disposition,count(*) FROM messages GROUP BY disposition')),'versions':self.db.execute('SELECT count(*) FROM versions').fetchone()[0],'source_views':dict(self.db.execute('SELECT transport,count(*) FROM projections GROUP BY transport')),'turns':self.db.execute('SELECT count(*) FROM turns').fetchone()[0],'exact_message_timestamps':self.db.execute("SELECT count(*) FROM messages WHERE disposition='retained' AND time IS NOT NULL").fetchone()[0],'new_parent_edges_inferred':0,'formal_memory_writes':0,'notion_writes':0,'counts':dict(self.counts),'filtered_this_run':dict(self.notices)}
    def capture(self,pages=None,through_byte=None):
        run=uuid.uuid4().hex;start=now();self.db.execute('INSERT INTO runs VALUES (?,?,NULL,NULL)',(run,start));self.db.commit()
        if pages:self.mcp(pages)
        bound=self.journal(through_byte);summary=self.build_preview();summary.update(run_id=run,through_byte=bound,started_at=start,ended_at=now())
        self.db.execute('UPDATE runs SET ended_at=?,summary=? WHERE id=?',(summary['ended_at'],canonical(summary),run));self.db.commit()
        atomic(self.work/'runs'/(run+'.json'),json.dumps(summary,ensure_ascii=False,indent=2));atomic(self.work/'latest.json',json.dumps(summary,ensure_ascii=False,indent=2));return summary

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['capture','preview','status']);p.add_argument('root');p.add_argument('--thread-id',required=True);p.add_argument('--pages');p.add_argument('--through-byte',type=int);a=p.parse_args()
    root=Path(a.root).resolve();lockpath=root/'04-Index/codex_capture_v05.lock'
    with lockpath.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);store=CodexCapture(root,a.thread_id)
        try:
            out=store.capture(a.pages,a.through_byte) if a.command=='capture' else store.build_preview() if a.command=='preview' else store.status()
            print(json.dumps(out,ensure_ascii=False,indent=2))
        finally:store.close()
if __name__=='__main__':main()
