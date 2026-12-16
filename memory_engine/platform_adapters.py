"""Explicit platform inputs only; Claude hook/log adapter is disabled without a pinned ID/path."""
import json,sqlite3
from pathlib import Path
from .incremental_store import canonical,atomic,sha,fingerprint
from .capture_protocol import validate
from .codex_capture import protected
from .event_capture import exclusive
from .runtime import locations

def capture_claude(root,session_id,path):
 root=Path(root).resolve();path=Path(path).resolve();work,cfg_path=locations(root);cfg=json.loads(cfg_path.read_text())
 rule=cfg.get('claude_sessions',{}).get(session_id)
 if not rule or not rule.get('enabled') or Path(rule['path']).resolve()!=path:raise PermissionError('Claude session/path not explicitly authorized')
 with exclusive(root):
  db=sqlite3.connect(root/'04-Index/codex_capture_v05.sqlite3')
  db.executescript('CREATE TABLE IF NOT EXISTS v1_adapter_messages(source TEXT,id TEXT,payload TEXT,PRIMARY KEY(source,id)); CREATE TABLE IF NOT EXISTS v1_adapter_state(source TEXT PRIMARY KEY,state TEXT);')
  key='claude-code:'+session_id;row=db.execute('SELECT state FROM v1_adapter_state WHERE source=?',(key,)).fetchone();state=json.loads(row[0]) if row else {};stat=path.stat();offset=state.get('offset',0);count=0;held=0
  try:
   with path.open('rb') as f:
    if state:
     if stat.st_ino!=state['inode'] or stat.st_dev!=state['device'] or stat.st_size<offset:raise RuntimeError('Claude source replaced/truncated')
     f.seek(max(0,offset-4096))
     if sha(f.read(offset-max(0,offset-4096)))!=state['anchor']:raise RuntimeError('Claude source boundary changed')
    f.seek(offset)
    while f.tell()<stat.st_size:
     pos=f.tell();line=f.readline()
     if not line.endswith(b'\n') or f.tell()>stat.st_size:f.seek(pos);break
     r=json.loads(line)
     if r.get('sessionId') and r['sessionId']!=session_id:raise PermissionError('Mixed session transcript')
     if r.get('type') in ('user','assistant') and not r.get('isMeta'):
      if r.get('sessionId')!=session_id:raise PermissionError('Message session identity absent')
      mid=r.get('uuid');content=r.get('message',{}).get('content',[])
      text=content if isinstance(content,str) else ''.join(x.get('text','') for x in content if x.get('type')=='text')
      if not mid or not text or protected(text):held+=1
      else:
       msg={'id':mid,'source_message_ids':[mid],'role':r['type'],'text':text,'content_hash':sha(text),'time':r.get('timestamp'),'parents':[r['parentUuid']] if r.get('parentUuid') else [],'branch_id':None,'relationship_status':'parentUuid_from_source; branch_not_exposed'}
       old=db.execute('SELECT payload FROM v1_adapter_messages WHERE source=? AND id=?',(key,mid)).fetchone()
       if not old or old[0]!=canonical(msg):db.execute('INSERT OR REPLACE INTO v1_adapter_messages VALUES (?,?,?)',(key,mid,canonical(msg)));count+=1
     offset=f.tell()
    f.seek(max(0,offset-4096));anchor=sha(f.read(offset-max(0,offset-4096)))
   messages=[json.loads(x[0]) for x in db.execute('SELECT payload FROM v1_adapter_messages WHERE source=? ORDER BY rowid',(key,))]
   signature=fingerprint(messages);revision=state.get('revision',0)+int(signature!=state.get('signature'))
   out=work/'platform-staging'/sha(key)/(str(max(revision,1))+'.json')
   if messages:
    env={'schema_version':'0.4','input_id':key,'revision':max(revision,1),'fictional':bool(rule.get('fictional',False)),'title':'Claude Code explicitly submitted session','source':{'platform':'claude','conversation_id':session_id,'url':None,'collector':'pinned_transcript_hook'},'messages':messages,'images':[],'entities':[],'claims':[],'projects':[],'topics':[]}
    validate(env);atomic(out,canonical(env))
   state={'offset':offset,'inode':stat.st_ino,'device':stat.st_dev,'anchor':anchor,'signature':signature,'revision':max(revision,1)}
   db.execute('INSERT OR REPLACE INTO v1_adapter_state VALUES (?,?)',(key,canonical(state)));db.commit()
   return {'status':'staged_only','new_or_changed':count,'messages':len(messages),'held_this_pass':held,'output':str(out) if messages else None,'offset':offset}
  except Exception:db.rollback();raise
  finally:db.close()
