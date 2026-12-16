"""V0.6 bounded foreground kqueue capture; no daemon, scheduler or model calls."""
import argparse
from contextlib import contextmanager, closing
import fcntl
import json
import os
from pathlib import Path
import resource
import select
import signal
import sqlite3
import subprocess
import time
import uuid
from .codex_capture import CodexCapture
from .capture import CaptureStore
from .capture_protocol import validate
from .incremental_store import atomic, canonical, fingerprint, now

DDL = '''
CREATE TABLE IF NOT EXISTS e6_seen(message_id TEXT PRIMARY KEY, content_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS e6_jobs(id TEXT PRIMARY KEY, payload_path TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, error_type TEXT, receipt TEXT);
CREATE TABLE IF NOT EXISTS e6_runs(id TEXT PRIMARY KEY, status TEXT, receipt TEXT);
'''

@contextmanager
def exclusive(root):
    # Same lock as V0.5; held during capture/queue changes, never while waiting for events.
    with (Path(root)/'04-Index/codex_capture_v05.lock').open('a') as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield

class EventEngine:
    def __init__(self, root, config, api=None, authorize_local=False, authorize_registry=False):
        self.root=Path(root).resolve(); self.config_path=Path(config).resolve()
        self.config=json.loads(self.config_path.read_text()); self.api=api
        self.local=authorize_local; self.remote=authorize_registry
        self.work=self.root/'02-Processed/batch13-events';self.work.mkdir(parents=True,exist_ok=True)
        self.scope=json.loads((self.root/'02-Processed/batch12-codex-capture/scope.json').read_text())
        self.tid=self.scope['thread_id']; self.path=Path(self.scope['rollout_path']).resolve()
        self.check_scope()
        self.db=sqlite3.connect(self.root/'04-Index/codex_capture_v05.sqlite3');self.db.row_factory=sqlite3.Row
        self.db.executescript(DDL);self.db.commit()
        self.metrics={'filesystem_events':0,'capture_batches':0,'journal_bytes_read':0,'queued_inputs':0,'model_calls':0,'registry_enabled':bool(self.config.get('publish_registry'))}
    def close(self): self.db.close()
    def check_scope(self):
        c=json.loads(self.config_path.read_text())
        if c!=self.config: raise PermissionError('Configuration changed; restart with reviewed scope')
        if not c.get('enabled') or self.tid not in c.get('allowed_thread_ids',[]):raise PermissionError('Thread not authorized')
        if self.tid in c.get('excluded_thread_ids',[]):raise PermissionError('Thread explicitly excluded')
        if self.path!=Path(c.get('journal_path','')).resolve():raise PermissionError('Journal path not pinned')
        # Inspect only the pinned file metadata, never discover additional project chats.
        with self.path.open('rb') as f: meta=json.loads(f.readline())['payload']
        if meta.get('id')!=self.tid:raise PermissionError('Journal identity mismatch')
        projects=[str(Path(x).resolve()) for x in c.get('allowed_project_paths',[])]
        if projects and str(Path(meta.get('cwd','')).resolve()) not in projects:raise PermissionError('Project not authorized')
        if str(Path(meta.get('cwd','')).resolve()) in [str(Path(x).resolve()) for x in c.get('excluded_project_paths',[])]:raise PermissionError('Project explicitly excluded')
        if c.get('auto_archive') and not self.local:raise PermissionError('Local archival requires explicit runtime authorization')
        if c.get('publish_registry') and (not c.get('auto_archive') or not self.remote):raise PermissionError('Registry requires separate runtime authorization')
    def activate(self):
        with exclusive(self.root):
            initialized=self.db.execute("SELECT 1 FROM checkpoints WHERE source='e6_activation'").fetchone()
            if initialized:return {'status':'already_initialized'}
            # Freeze the V0.5 checkpoint; old successful messages must never auto-archive.
            self.db.execute("INSERT OR IGNORE INTO e6_seen SELECT id,content_hash FROM messages")
            baseline=self.db.execute('SELECT count(*) FROM e6_seen').fetchone()[0]
            self.db.execute('INSERT INTO checkpoints VALUES (?,?)',('e6_activation',canonical({'at':now(),'baseline_message_records':baseline,'thread_id':self.tid})))
            self.db.commit();return {'status':'initialized','baseline_message_records':baseline}
    def enqueue(self, env):
        validate(env)
        if env['source']['conversation_id']!=self.tid:raise PermissionError('Input conversation outside scope')
        if not env.get('fictional') and env['source']['platform']!='codex':raise PermissionError('Unexpected real source platform')
        ident=fingerprint(env);path=self.work/'queue'/(ident+'.json')
        if self.db.execute('SELECT 1 FROM e6_jobs WHERE id=?',(ident,)).fetchone():return ident
        atomic(path,canonical(env));self.db.execute('INSERT INTO e6_jobs(id,payload_path,status) VALUES (?,?,?)',(ident,str(path),'pending'));self.metrics['queued_inputs']+=1
        return ident
    def drain(self):
        for job in self.db.execute("SELECT * FROM e6_jobs WHERE status IN ('pending','failed','processing') AND attempts<3 ORDER BY rowid").fetchall():
            self.check_scope();env=json.loads(Path(job['payload_path']).read_text())
            if fingerprint(env)!=job['id']:raise RuntimeError('Queue payload hash changed')
            real=not env.get('fictional');self.db.execute("UPDATE e6_jobs SET status='processing',attempts=attempts+1 WHERE id=?",(job['id'],));self.db.commit()
            store=None;archive_lock=None
            try:
                if real and not self.config.get('auto_archive'):
                    result={'status':'staged','formal_writes':0,'registry_writes':0}
                else:
                    if real and not self.local:raise PermissionError('Real local publication disabled')
                    archive_lock=(self.root/'04-Index/incremental_v02.lock').open('a')
                    fcntl.flock(archive_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    store=CaptureStore(self.root);result=store.apply(env,allow_real=self.local)
                    if result['status']=='conflict':raise RuntimeError('Local conflict; preserve candidate')
                    if self.config.get('publish_registry') or (env.get('fictional') and self.api is not None):
                        if real and not self.remote:raise PermissionError('Real Registry publication disabled')
                        if self.api is None:raise RuntimeError('Authorized Registry transport not supplied')
                        result=store.publish(result['memory_id'],self.api,allow_real=self.remote)
                        if result['status']=='conflict':raise RuntimeError('Registry conflict; preserve candidate')
                self.db.execute('UPDATE e6_jobs SET status=?,receipt=?,error_type=NULL WHERE id=?',('staged' if real and not self.config.get('auto_archive') else 'done',canonical(result),job['id']));self.db.commit()
            except Exception as exc:
                self.db.execute("UPDATE e6_jobs SET status='failed',error_type=? WHERE id=?",(type(exc).__name__,job['id']));self.db.commit()
                raise
            finally:
                if store:store.close()
                if archive_lock:archive_lock.close()
    def tick(self, process=True):
        self.check_scope()
        with exclusive(self.root):
            if not self.db.execute("SELECT 1 FROM checkpoints WHERE source='e6_activation'").fetchone():raise RuntimeError('Run init before watch')
            store=CodexCapture(self.root,self.tid)
            try:
                offset=store.journal();self.metrics['capture_batches']+=1;self.metrics['journal_bytes_read']+=store.counts.get('journal_bytes_read',0)
                rows=store.db.execute("SELECT m.* FROM messages m LEFT JOIN e6_seen s ON s.message_id=m.id WHERE s.message_id IS NULL OR s.content_hash!=m.content_hash ORDER BY m.rowid").fetchall()
                eligible=[r for r in rows if r['disposition']=='retained' and r['id'] not in self.config.get('excluded_message_ids',[])]
                if eligible:
                    store.build_preview()
                    full=json.loads((store.work/'input_v04.json').read_text());ids={r['id'] for r in eligible}
                    previous=self.db.execute("SELECT payload_path FROM e6_jobs ORDER BY rowid DESC LIMIT 1").fetchone()
                    prior=json.loads(Path(previous[0]).read_text()) if previous else {}
                    ids.update(m['id'] for m in prior.get('messages',[]))
                    env={**full,'input_id':'event-'+self.tid,'revision':prior.get('revision',0)+1,'messages':[m for m in full['messages'] if m['id'] in ids and m['id'] not in self.config.get('excluded_message_ids',[])]}
                    env['title']=self.config.get('archive_title',env['title'])
                    env['source']={**env['source'],'capture_mode':'event_archive' if self.config.get('auto_archive') else 'event_staging','event_checkpoint_byte':offset}
                    if self.config.get('archive_summary'):
                        env['source']['archive_summary']=self.config['archive_summary']
                    policy=self.root/'policy.json'
                    if policy.exists():
                        terms=json.loads(policy.read_text())['exclude_terms']
                        if any(x and x in m['text'] for m in env['messages'] for x in terms):raise PermissionError('Policy hold before publication')
                    self.enqueue(env)
                for r in rows:self.db.execute('INSERT OR REPLACE INTO e6_seen VALUES (?,?)',(r['id'],r['content_hash']))
                self.db.commit()
                if process:self.drain()
                return {'offset':offset,'new_or_changed_records':len(rows),'eligible_messages':len(eligible),'jobs':self.status()['jobs']}
            finally:store.close()
    def status(self):
        return {'thread_id':self.tid,'jobs':dict(self.db.execute('SELECT status,count(*) FROM e6_jobs GROUP BY status')),'metrics':self.metrics,'auto_archive':self.config.get('auto_archive',False),'publish_registry':self.config.get('publish_registry',False)}
    def watch(self,seconds=30,debounce=0.5,max_delay=2):
        if not hasattr(select,'kqueue'):raise RuntimeError('macOS/BSD kqueue required; no polling fallback')
        if not 0<seconds<=3600:raise ValueError('Foreground session must be bounded to 1 hour')
        run=uuid.uuid4().hex;start=time.monotonic();cpu=time.process_time();stop=[False]
        wake_read,wake_write=os.pipe()
        def stopping(*_):
            stop[0]=True
            os.write(wake_write,b'x')
        old={s:signal.signal(s,stopping) for s in (signal.SIGINT,signal.SIGTERM)}
        note=select.KQ_NOTE_WRITE|select.KQ_NOTE_EXTEND|select.KQ_NOTE_RENAME|select.KQ_NOTE_DELETE|select.KQ_NOTE_REVOKE
        receipt={'run_id':run,'status':'running','started_at':now(),'pid':os.getpid()}
        self.db.execute('INSERT INTO e6_runs VALUES (?,?,?)',(run,'running',canonical(receipt)));self.db.commit()
        try:
            with self.path.open('rb') as source,closing(select.kqueue()) as queue:
                queue.control([select.kevent(source.fileno(),filter=select.KQ_FILTER_VNODE,flags=select.KQ_EV_ADD|select.KQ_EV_CLEAR,fflags=note),select.kevent(wake_read,filter=select.KQ_FILTER_READ,flags=select.KQ_EV_ADD)],0,0)
                self.tick() # Recover appended records and durable jobs once, then block in kernel.
                atomic(self.work/'listener.json',canonical(receipt));print('listener_ready',flush=True)
                due=None;first=None
                while not stop[0] and time.monotonic()-start<seconds:
                    deadline=start+seconds;timeout=max(0,min(deadline,due or deadline)-time.monotonic())
                    events=queue.control(None,2,timeout)
                    if stop[0]:break
                    if events:
                        self.metrics['filesystem_events']+=len(events)
                        if any(e.fflags&(select.KQ_NOTE_DELETE|select.KQ_NOTE_RENAME|select.KQ_NOTE_REVOKE) for e in events):raise RuntimeError('Pinned source moved or revoked; manual scoped reconciliation required')
                        t=time.monotonic();first=first or t;due=min(t+debounce,first+max_delay)
                    if due and time.monotonic()>=due:
                        self.tick();due=None;first=None
                if due:self.tick()
            receipt['status']='stopped' if stop[0] else 'completed'
        except BaseException as exc:
            receipt.update(status='failed',error_type=type(exc).__name__);raise
        finally:
            for s,handler in old.items():signal.signal(s,handler)
            os.close(wake_read);os.close(wake_write)
            receipt.update(ended_at=now(),wall_seconds=round(time.monotonic()-start,4),cpu_seconds=round(time.process_time()-cpu,4),peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,**self.status())
            self.db.execute('UPDATE e6_runs SET status=?,receipt=? WHERE id=?',(receipt['status'],canonical(receipt),run));self.db.commit()
            atomic(self.work/'runs'/(run+'.json'),canonical(receipt));atomic(self.work/'listener.json',canonical(receipt))
        return receipt

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['init','watch','once','status']);p.add_argument('root');p.add_argument('--config',required=True);p.add_argument('--seconds',type=float,default=30);p.add_argument('--authorize-local-real',action='store_true');p.add_argument('--authorize-registry-real',action='store_true');a=p.parse_args()
    engine=EventEngine(a.root,a.config,authorize_local=a.authorize_local_real,authorize_registry=a.authorize_registry_real)
    api=None
    try:
        if engine.config.get('publish_registry') and a.command in ('once','watch'):
            from .notion_parallel import PooledREST
            token=subprocess.run(['security','find-generic-password','-s','PAME.Public.Notion','-a','internal-integration','-w'],capture_output=True,text=True,check=True).stdout.strip()
            api=PooledREST(token,engine.work/'requests.jsonl',3);engine.api=api
        if a.command=='status':result=engine.status()
        else:
            with (Path(a.root)/'04-Index/event_capture_v06.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                result=engine.activate() if a.command=='init' else engine.watch(a.seconds) if a.command=='watch' else engine.tick()
        print(json.dumps(result,ensure_ascii=False,indent=2))
    finally:
        engine.close()
        if api:api.pool.close()
if __name__=='__main__':main()
