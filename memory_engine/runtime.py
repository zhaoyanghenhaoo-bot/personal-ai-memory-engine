"""V1.0 launchd worker. Kernel events, durable outbox, bounded network retry."""
import json,os,resource,select,signal,subprocess,time,fcntl
from pathlib import Path
from contextlib import closing
from .event_capture import EventEngine,exclusive
from .capture import CaptureStore
from .incremental_store import atomic,canonical,now
from .notion_parallel import PooledREST,ReadFailure,APIError
from .notion_migrate import UncertainWrite

LABEL='org.pame.public.agent'
def locations(root):
    root=Path(root).resolve();work=root/'02-Processed/runtime-v1';work.mkdir(parents=True,exist_ok=True)
    return work,work/'settings.json'

def retry_kind(exc):
    if isinstance(exc,(ReadFailure,OSError,subprocess.CalledProcessError)):return 'retry'
    if isinstance(exc,APIError) and (exc.status>=500 or exc.status==429):return 'retry'
    if isinstance(exc,UncertainWrite):return 'reconcile'
    return 'blocked'

class LazyAPI:
    def __init__(self,path):self.path=path;self.api=None
    def request(self,*args,**kwargs):
        if self.api is None:
            token=os.environ.get('PAME_NOTION_TOKEN') or subprocess.run(['security','find-generic-password','-s','PAME.Public.Notion','-a','internal-integration','-w'],capture_output=True,text=True,check=True).stdout.strip()
            self.api=PooledREST(token,self.path,3)
        return self.api.request(*args,**kwargs)
    def close(self):
        if self.api:self.api.pool.close()

def state_read(db):
    row=db.execute("SELECT state FROM checkpoints WHERE source='v1_runtime'").fetchone()
    return json.loads(row[0]) if row else {'failures':0,'retry_at':0,'blocked':False}
def state_save(db,state):
    db.execute('INSERT OR REPLACE INTO checkpoints VALUES (?,?)',('v1_runtime',canonical(state)));db.commit()

class Worker:
    def __init__(self,root):
        self.root=Path(root).resolve();self.work,self.settings_path=locations(root);self.settings=json.loads(self.settings_path.read_text())
        self.engine=EventEngine(root,self.settings['event_config'],authorize_local=True,authorize_registry=True)
        self.engine.db.execute('CREATE TABLE IF NOT EXISTS v1_manual_outbox(id TEXT PRIMARY KEY,payload_path TEXT,status TEXT,attempts INTEGER DEFAULT 0,error_type TEXT,receipt TEXT,publish INTEGER)');self.engine.db.commit()
        self.api=LazyAPI(self.work/'requests.jsonl');self.engine.api=self.api
        for name in ('requests.jsonl','service.stdout.log','service.stderr.log'):
            path=self.work/name
            if path.exists() and path.stat().st_size>5*1024*1024:
                path.replace(self.work/(name+'.'+str(int(time.time()))))
        self.state=state_read(self.engine.db);self.stop=False;self.started=time.monotonic();self.cpu=time.process_time()
        self.publish_due=time.time();self.publications=0
    def snapshot(self,status='running',**extra):
        state={'status':status,'pid':os.getpid(),'started_at':getattr(self,'started_at',now()),'last_activity':now(),'mode':self.settings['mode'],'source_thread':self.engine.tid,'jobs':self.engine.status()['jobs'],'metrics':self.engine.metrics,'publication_passes':self.publications,'retry':self.state,'cpu_seconds':round(time.process_time()-self.cpu,4),'wall_seconds':round(time.monotonic()-self.started,3),'rss_peak_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,**extra}
        atomic(self.work/'status.json',canonical(state))
    def pending(self):
        row=self.engine.db.execute("SELECT 'event' AS queue,* FROM e6_jobs WHERE status IN ('pending','failed','processing') ORDER BY rowid LIMIT 1").fetchone()
        return row or self.engine.db.execute("SELECT 'manual' AS queue,* FROM v1_manual_outbox WHERE status IN ('pending','failed','processing') ORDER BY rowid LIMIT 1").fetchone()
    def manual_drain(self):
        for job in self.engine.db.execute("SELECT * FROM v1_manual_outbox WHERE status IN ('pending','failed','processing') ORDER BY rowid").fetchall():
            env=json.loads(Path(job['payload_path']).read_text())
            from .incremental_store import fingerprint
            if fingerprint(env)!=job['id']:raise RuntimeError('Manual payload changed')
            self.engine.db.execute("UPDATE v1_manual_outbox SET status='processing',attempts=attempts+1 WHERE id=?",(job['id'],));self.engine.db.commit()
            try:
                with (self.root/'04-Index/incremental_v02.lock').open('a') as lock:
                    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);store=CaptureStore(self.root)
                    try:
                        result=store.apply(env,allow_real=True)
                        if result['status']=='conflict':raise RuntimeError('Manual local conflict')
                        if job['publish']:result=store.publish(result['memory_id'],self.api,allow_real=True)
                        if result['status']=='conflict':raise RuntimeError('Manual remote conflict')
                    finally:store.close()
                self.engine.db.execute("UPDATE v1_manual_outbox SET status='done',error_type=NULL,receipt=? WHERE id=?",(canonical(result),job['id']));self.engine.db.commit()
            except Exception as exc:
                self.engine.db.execute("UPDATE v1_manual_outbox SET status='failed',error_type=? WHERE id=?",(type(exc).__name__,job['id']));self.engine.db.commit();raise
    def publish(self):
        if self.state.get('blocked') or time.time()<self.state.get('retry_at',0) or not self.pending():return
        try:
            with exclusive(self.root):
                # Existing transport reconciles uncertain writes before any repeat mutation.
                job=self.pending()
                if job and job['attempts']>=3:
                    table='e6_jobs' if job['queue']=='event' else 'v1_manual_outbox'
                    self.engine.db.execute('UPDATE '+table+' SET attempts=0 WHERE id=?',(job['id'],));self.engine.db.commit()
                self.engine.drain();self.manual_drain()
                self.engine.db.execute('INSERT OR REPLACE INTO checkpoints VALUES (?,?)',('v1_mcp_pending',canonical({'status':'review_pending_host','page_id':self.settings.get('native_project_id'),'at':now(),'reason':'New detailed record published; review durable short-memory changes through MCP, not every message needs a summary.'})));self.engine.db.commit()
            self.state={'failures':0,'retry_at':0,'blocked':False};self.publications+=1
        except Exception as exc:
            kind=retry_kind(exc);n=self.state.get('failures',0)+1
            blocked=kind=='blocked' or (kind=='reconcile' and n>=3)
            self.state={'failures':n,'retry_at':time.time()+min(60*2**min(n-1,4),900),'blocked':blocked,'error_type':type(exc).__name__,'http_status':getattr(exc,'status',None),'handling':kind,'job_id':self.pending()['id'] if self.pending() else None}
        state_save(self.engine.db,self.state);self.snapshot('blocked_sync' if self.state.get('blocked') else 'running')
        self.publish_due=time.time()+self.settings.get('publish_interval_seconds',30)
    def run(self):
        self.started_at=now()
        if self.settings['mode']!='running':self.snapshot(self.settings['mode']);return
        reader,writer=os.pipe();os.set_blocking(writer,False)
        def stopping(*_):
            self.stop=True
            try:os.write(writer,b'x')
            except BlockingIOError:pass
        handlers={s:signal.signal(s,stopping) for s in (signal.SIGTERM,signal.SIGINT)}
        try:
            with (self.root/'04-Index/event_capture_v06.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                wake=self.work/'wake';wake.touch(exist_ok=True)
                with self.engine.path.open('rb') as src,wake.open('rb') as control,closing(select.kqueue()) as q:
                    flags=select.KQ_NOTE_WRITE|select.KQ_NOTE_EXTEND|select.KQ_NOTE_RENAME|select.KQ_NOTE_DELETE|select.KQ_NOTE_REVOKE
                    q.control([select.kevent(src.fileno(),filter=select.KQ_FILTER_VNODE,flags=select.KQ_EV_ADD|select.KQ_EV_CLEAR,fflags=flags),select.kevent(reader,filter=select.KQ_FILTER_READ,flags=select.KQ_EV_ADD),select.kevent(control.fileno(),filter=select.KQ_FILTER_VNODE,flags=select.KQ_EV_ADD|select.KQ_EV_CLEAR,fflags=select.KQ_NOTE_WRITE)],0,0)
                    self.engine.tick(process=False);self.snapshot();self.publish()
                    due=None;first=None
                    while not self.stop:
                        pending=self.pending();times=[]
                        if due:times.append(due)
                        if pending and not self.state.get('blocked'):times.append(max(self.publish_due,self.state.get('retry_at',0)))
                        timeout=max(0,min(times)-time.time()) if times else None
                        events=q.control(None,3,timeout)
                        if self.stop:break
                        if events:
                            self.engine.metrics['filesystem_events']+=len(events)
                            if any(e.fflags&(select.KQ_NOTE_RENAME|select.KQ_NOTE_DELETE|select.KQ_NOTE_REVOKE) for e in events):
                                self.snapshot('blocked_source',error_type='PinnedSourceChanged');return
                            t=time.time();first=first or t;due=min(t+2,first+10)
                        if due and time.time()>=due:
                            self.engine.tick(process=False);due=None;first=None;self.snapshot()
                        if self.pending() and time.time()>=self.publish_due:self.publish()
                    self.snapshot('stopped')
        except Exception as exc:
            self.snapshot('failed',error_type=type(exc).__name__)
            raise
        finally:
            for s,h in handlers.items():signal.signal(s,h)
            os.close(reader);os.close(writer)
    def close(self):self.engine.close();self.api.close()

def serve(root):
    worker=None
    try:
        worker=Worker(root);worker.run()
    except Exception as exc:
        # Metadata only; no payload/secret in launchd logs.
        print(canonical({'at':now(),'error_type':type(exc).__name__}),flush=True)
        return 1
    finally:
        if worker:worker.close()
    return 0
