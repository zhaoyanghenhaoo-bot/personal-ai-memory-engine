import json,tempfile,unittest,time,subprocess,sys,signal
from pathlib import Path
from unittest.mock import patch
from memory_engine.codex_capture import CodexCapture
from memory_engine.event_capture import EventEngine
from memory_engine.runtime import Worker,ReadFailure,UncertainWrite,retry_kind,APIError,state_read
from memory_engine.platform_adapters import capture_claude
from memory_engine.incremental_sources import mcp_envelopes
class RuntimeTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve();self.work=self.root/'02-Processed/runtime-v1';self.work.mkdir(parents=True);old=self.root/'02-Processed/batch12-codex-capture';old.mkdir();(self.root/'04-Index').mkdir()
  self.log=self.root/'rollout-fixture.jsonl';self.log.write_text(json.dumps({'type':'session_meta','payload':{'id':'fixture','cwd':str(self.root)}})+'\n');(old/'scope.json').write_text(json.dumps({'thread_id':'fixture','rollout_path':str(self.log)}))
  s=CodexCapture(self.root,'fixture');s.capture();s.close();self.ec=self.work/'event.json';self.ec.write_text(json.dumps({'enabled':True,'allowed_thread_ids':['fixture'],'journal_path':str(self.log),'auto_archive':True,'publish_registry':True}))
  self.cfg={'mode':'running','event_config':str(self.ec),'claude_sessions':{}};(self.work/'settings.json').write_text(json.dumps(self.cfg));self.w=Worker(self.root);self.w.engine.activate()
 def tearDown(self):self.w.close();self.tmp.cleanup()
 def message(self,id='u'):
  with self.log.open('a') as f:f.write(json.dumps({'type':'response_item','payload':{'type':'message','id':id,'role':'user','content':[{'type':'input_text','text':'fictional test '+id}]}})+'\n')
 def test_capture_continues_while_network_down(self):
  self.message();self.w.engine.tick(process=False)
  self.w.engine.drain=lambda:(_ for _ in ()).throw(ReadFailure('offline'))
  self.w.publish();self.assertFalse(self.w.state['blocked']);self.assertGreater(self.w.state['retry_at'],time.time())
  self.message('u2');self.w.engine.tick(process=False);self.assertEqual(self.w.engine.status()['jobs'],{'pending':2})
  self.assertEqual(state_read(self.w.engine.db)['error_type'],'ReadFailure')
 def test_reconcile_is_bounded(self):
  self.message();self.w.engine.tick(process=False);self.w.engine.drain=lambda:(_ for _ in ()).throw(UncertainWrite('unknown'))
  for _ in range(3):self.w.state['retry_at']=0;self.w.publish()
  self.assertTrue(self.w.state['blocked'])
 def test_permission_blocked_not_hot_retry(self):
  self.assertEqual(retry_kind(APIError(403,'forbidden')),'blocked');self.assertEqual(retry_kind(APIError(503,'unavailable')),'retry')
 def test_claude_denies_before_open(self):
  with self.assertRaises(PermissionError):capture_claude(self.root,'other','/does/not/exist')
 def test_claude_hook_incremental_originals(self):
  path=self.root/'claude.jsonl';self.cfg['claude_sessions']={'sample':{'enabled':True,'path':str(path),'fictional':True}};(self.work/'settings.json').write_text(json.dumps(self.cfg))
  def add(mid,role,content,parent=None):
   with path.open('a') as f:f.write(json.dumps({'sessionId':'sample','uuid':mid,'type':role,'parentUuid':parent,'timestamp':'2026-12-13T00:00:00Z','message':{'content':content}})+'\n')
  add('u','user','原文\r\nЯ');add('a','assistant',[{'type':'thinking','thinking':'PRIVATE_SENTINEL'},{'type':'text','text':'visible'}],'u')
  a=capture_claude(self.root,'sample',path);self.assertEqual(a['messages'],2);self.assertEqual(capture_claude(self.root,'sample',path)['new_or_changed'],0)
  env=json.loads(Path(a['output']).read_text());self.assertEqual(env['messages'][0]['text'],'原文\r\nЯ');self.assertNotIn('PRIVATE_SENTINEL',json.dumps(env));self.assertEqual(env['messages'][1]['parents'],['u'])
  add('u2','user','next');self.assertEqual(capture_claude(self.root,'sample',path)['new_or_changed'],1)
 def test_claude_wrong_session_rolls_back(self):
  path=self.root/'claude.jsonl';path.write_text(json.dumps({'sessionId':'WRONG','type':'user'})+'\n');self.cfg['claude_sessions']={'sample':{'enabled':True,'path':str(path)}};(self.work/'settings.json').write_text(json.dumps(self.cfg))
  with self.assertRaises(PermissionError):capture_claude(self.root,'sample',path)
 def test_manual_outbox_exact_and_duplicate_recovery(self):
  from memory_engine.incremental_store import fingerprint,canonical
  repo=Path(__file__).resolve().parents[1];env=json.loads((repo/'examples/capture_fictional_v1.json').read_text());key=fingerprint(env);path=self.work/'manual.json';path.write_text(canonical(env))
  self.w.engine.db.execute('INSERT INTO v1_manual_outbox(id,payload_path,status,publish) VALUES (?,?,?,0)',(key,str(path),'pending'));self.w.engine.db.commit()
  self.w.manual_drain();self.assertEqual(self.w.engine.db.execute('SELECT status FROM v1_manual_outbox').fetchone()[0],'done')
  self.w.engine.db.execute("UPDATE v1_manual_outbox SET status='processing'");self.w.engine.db.commit();self.w.manual_drain()
  import sqlite3
  db=sqlite3.connect(self.root/'04-Index/ledger.sqlite3');self.assertEqual(db.execute('SELECT count(*) FROM c4_versions').fetchone()[0],1);db.close()
  self.assertFalse((self.root/'03-Memory').exists())
 def test_worker_kernel_event_and_graceful_exit(self):
  cfg=json.loads(self.ec.read_text());cfg.update(auto_archive=False,publish_registry=False);self.ec.write_text(json.dumps(cfg))
  repo=Path(__file__).resolve().parents[1]
  proc=subprocess.Popen([sys.executable,str(repo/'scripts/pame.py'),'--root',str(self.root),'serve'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
  try:
   limit=time.monotonic()+3
   while not (self.work/'status.json').exists() and time.monotonic()<limit:time.sleep(.03)
   self.assertTrue((self.work/'status.json').exists());self.message('event')
   limit=time.monotonic()+4
   while not self.w.engine.db.execute('SELECT 1 FROM e6_jobs').fetchone() and time.monotonic()<limit:time.sleep(.05)
   self.assertEqual(self.w.engine.db.execute('SELECT status FROM e6_jobs').fetchone()[0],'staged')
   proc.send_signal(signal.SIGTERM);out,err=proc.communicate(timeout=3);self.assertEqual(proc.returncode,0,err)
   status=json.loads((self.work/'status.json').read_text());self.assertEqual(status['status'],'stopped');self.assertGreaterEqual(status['metrics']['filesystem_events'],1)
  finally:
   if proc.poll() is None:proc.kill();proc.communicate()
 def test_partial_mcp_scope_not_fake_full_listing(self):
  id='11111111-1111-1111-1111-111111111111';b={'workspace_id':id,'database_id':id,'data_source_id':id,'read_only_remote':True,'complete_listing':False,'explicit_page_ids':[id],'rows':[{'url':id,'Title':'test'}],'pages':[{'id':id,'text':'<content>hello</content>'}]}
  self.assertEqual(len(list(mcp_envelopes(b,id,id))),1);b['explicit_page_ids']=[]
  with self.assertRaises(ValueError):list(mcp_envelopes(b,id,id))
if __name__=='__main__':unittest.main()
