"""pame: one local management entry, no model calls and no chat discovery."""
import argparse,fcntl,json,os,plistlib,shlex,sqlite3,subprocess,sys
from pathlib import Path
from .runtime import LABEL,locations,serve,state_read,state_save
from .incremental_store import atomic,canonical,now
REPO=Path(__file__).resolve().parents[1]
def defaults():return Path.home()/'.pame'
def target():return f'gui/{os.getuid()}/{LABEL}'
def plist_path():return Path.home()/'Library/LaunchAgents'/(LABEL+'.plist')
def launch(*args):return subprocess.run(['launchctl',*args],capture_output=True,text=True)
def settings(root):
 work,path=locations(root);return work,path,json.loads(path.read_text())
def launch_state():
 p=launch('print',target());out={'loaded':p.returncode==0}
 if p.returncode==0:
  for line in p.stdout.splitlines():
   k,sep,v=line.strip().partition(' = ')
   if sep and k in ('state','pid','last exit code','runs'):out[k]=v
 return out

def install(root):
 work,path,cfg=settings(root);entry=Path(__file__).with_name('public.py')
 spec={'Label':LABEL,'ProgramArguments':[sys.executable,'-m','memory_engine.public','--root',str(Path(root).resolve()),'serve'],'WorkingDirectory':str(REPO),'RunAtLoad':True,'KeepAlive':{'SuccessfulExit':False},'ThrottleInterval':60,'ExitTimeOut':120,'ProcessType':'Background','StandardOutPath':str(work/'service.stdout.log'),'StandardErrorPath':str(work/'service.stderr.log'),'EnvironmentVariables':{'PYTHONUNBUFFERED':'1'}}
 path_plist=plist_path();path_plist.parent.mkdir(parents=True,exist_ok=True)
 if path_plist.exists() and plistlib.loads(path_plist.read_bytes()).get('Label')!=LABEL:raise PermissionError('Unexpected existing LaunchAgent')
 path_plist.write_bytes(plistlib.dumps(spec));path_plist.chmod(0o600)
 return {'plist':str(path_plist)}
def control(root,command):
 work,path,cfg=settings(root)
 if command in ('stop','pause'):
  cfg['mode']='paused' if command=='pause' else 'stopped';atomic(path,canonical(cfg));launch('disable',target());p=launch('bootout',target())
  return {'mode':cfg['mode'],'launchd':launch_state()}
 cfg['mode']='running';atomic(path,canonical(cfg));launch('enable',target())
 if not plist_path().exists():install(root)
 if not launch_state()['loaded']:
  p=launch('bootstrap',f'gui/{os.getuid()}',str(plist_path()))
  if p.returncode:raise RuntimeError('launchctl bootstrap failed: '+p.stderr.strip())
 else:
  p=launch('kickstart',target())
 return {'mode':'running','launchd':launch_state()}
def report(root):
 work,path,cfg=settings(root);db=sqlite3.connect(Path(root)/'04-Index/codex_capture_v05.sqlite3');db.row_factory=sqlite3.Row
 event=json.loads(Path(cfg['event_config']).read_text());result={'mode':cfg['mode'],'launchd':launch_state(),'allowed_threads':event['allowed_thread_ids'],'auto_archive':event['auto_archive'],'registry':event['publish_registry'],'queue':dict(db.execute('SELECT status,count(*) FROM e6_jobs GROUP BY status')),'retry':state_read(db),'mcp_pending':cfg.get('mcp_pending',[])}
 if (work/'status.json').exists():result['last_activity']=json.loads((work/'status.json').read_text())
 if db.execute("SELECT 1 FROM sqlite_master WHERE name='v1_manual_outbox'").fetchone():result['manual_queue']=dict(db.execute('SELECT status,count(*) FROM v1_manual_outbox GROUP BY status'))
 row=db.execute("SELECT state FROM checkpoints WHERE source='v1_mcp_pending'").fetchone()
 if row:result['mcp_review']=json.loads(row[0])
 db.close();return result

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',default=str(defaults()));sub=p.add_subparsers(dest='command',required=True)
 for c in ['install','start','stop','pause','resume','status','recent','pending','retry','serve']:sub.add_parser(c)
 w=sub.add_parser('whitelist');w.add_argument('action',choices=['list','enable-current','disable-current']);
 s=sub.add_parser('submit');s.add_argument('--file',required=True);s.add_argument('--archive-real',action='store_true');s.add_argument('--publish',action='store_true')
 c=sub.add_parser('capture-claude');c.add_argument('--session-id',required=True);c.add_argument('--path',required=True)
 sub.add_parser('hook-claude')
 m=sub.add_parser('sync-mcp');m.add_argument('--snapshot',required=True)
 a=p.parse_args();root=Path(a.root).resolve()
 if a.command=='serve':raise SystemExit(serve(root))
 if a.command=='install':out=install(root)
 elif a.command in ('start','resume','stop','pause'):out=control(root,a.command)
 elif a.command=='status':out=report(root)
 elif a.command in ('recent','pending'):
  db=sqlite3.connect(root/'04-Index/codex_capture_v05.sqlite3');db.row_factory=sqlite3.Row
  clause="status='done'" if a.command=='recent' else "status IN ('pending','failed','processing')"
  out=[dict(r) for r in db.execute("SELECT 'event' AS queue,id,status,attempts,error_type,receipt FROM e6_jobs WHERE "+clause+' ORDER BY rowid DESC LIMIT 10')]
  if db.execute("SELECT 1 FROM sqlite_master WHERE name='v1_manual_outbox'").fetchone():out += [dict(r) for r in db.execute("SELECT 'manual' AS queue,id,status,attempts,error_type,receipt FROM v1_manual_outbox WHERE "+clause+' ORDER BY rowid DESC LIMIT 10')]
  db.close()
 elif a.command=='retry':
  control(root,'pause');db=sqlite3.connect(root/'04-Index/codex_capture_v05.sqlite3');state_save(db,{'blocked':False,'retry_at':0,'failures':0,'manual_retry_at':now()});db.close();out=control(root,'resume')
 elif a.command=='whitelist':
  work,path,cfg=settings(root);ep=Path(cfg['event_config']);ec=json.loads(ep.read_text())
  if a.action!='list':
   control(root,'pause');tid=json.loads((root/'02-Processed/batch12-codex-capture/scope.json').read_text())['thread_id']
   ec['allowed_thread_ids']=[tid] if a.action=='enable-current' else [];atomic(ep,canonical(ec))
  out={'threads':ec['allowed_thread_ids'],'excluded':ec['excluded_thread_ids'],'projects':ec['allowed_project_paths'],'claude_allowlist':cfg.get('claude_sessions',{}),'notice':'Only pinned Codex session supported for automatic archival. Additions need separate authorization; no project-wide discovery.'}
 elif a.command=='submit':
  from .capture_protocol import load_input,prepare
  env=load_input(a.file);preview=prepare(env)
  if not a.archive_real and not env['fictional']:out={'status':'preview_only','memory_id':preview['memory_id'],'messages':len(preview['messages']),'issues':preview['issues']}
  else:
   from .runtime import Worker
   from .incremental_store import fingerprint
   worker=Worker(root)
   try:
    key=fingerprint(env);path=worker.work/'manual-queue'/(key+'.json')
    if not worker.engine.db.execute('SELECT 1 FROM v1_manual_outbox WHERE id=?',(key,)).fetchone():
     atomic(path,canonical(env));worker.engine.db.execute('INSERT INTO v1_manual_outbox(id,payload_path,status,publish) VALUES (?,?,?,?)',(key,str(path),'pending',int(a.publish)));worker.engine.db.commit()
    (worker.work/'wake').write_text(now())
    out={'status':'queued','id':key,'publish_requested':a.publish,'notice':'Service consumes queue when running; source is this explicitly submitted file only.'}
   finally:worker.close()
 elif a.command in ('capture-claude','hook-claude'):
  from .platform_adapters import capture_claude
  if a.command=='hook-claude':
   event=json.load(sys.stdin);out=capture_claude(root,event['session_id'],event['transcript_path'])
  else:out=capture_claude(root,a.session_id,a.path)
 elif a.command=='sync-mcp':
  from .incremental import main as sync_main
  sys.argv=['incremental','apply-mcp',str(root),'--snapshot',a.snapshot];sync_main();return
 print(json.dumps(out,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
