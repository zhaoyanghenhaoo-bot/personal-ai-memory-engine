import copy,json,os,signal,subprocess,sys,tempfile,time,unittest
from pathlib import Path
from memory_engine.event_capture import EventEngine
from memory_engine.codex_capture import CodexCapture
from memory_engine.registry import val
ROOT=Path(__file__).resolve().parents[1]

class FakeREST:
    """In-memory transport exercises actual V0.4 publish + V0.3 Registry code."""
    def __init__(self):self.pages={};self.blocks={};self.creates=0
    def props(self,p):return {k:{'type':next(iter(v)),**v} for k,v in p.items()}
    def request(self,method,path,data=None):
        if path=='users/me':return {'bot':{'workspace_id':'11111111-1111-1111-1111-111111111111'}}
        if path=='pages/root':return {'id':'root'}
        if path.endswith('/query'):
            mid=data['filter']['rich_text']['equals'];return {'results':[p for p in self.pages.values() if val(p,'Memory ID')==mid],'has_more':False}
        if method=='POST' and path=='pages':
            self.creates+=1;pid='page'+str(self.creates);self.pages[pid]={'id':pid,'url':'https://example.invalid/'+pid,'properties':self.props(data['properties'])};self.blocks[pid]=copy.deepcopy(data['children']);return self.pages[pid]
        if path.startswith('blocks/'):
            pid=path.split('/')[1]
            if method=='PATCH':self.blocks[pid]+=copy.deepcopy(data['children'])
            return {'results':self.blocks[pid],'has_more':False}
        if path.startswith('pages/'):
            pid=path.split('/')[1]
            if method=='PATCH':self.pages[pid]['properties'].update(self.props(data['properties']))
            return self.pages[pid]
        raise AssertionError((method,path))

class EventsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        work=self.root/'02-Processed/batch12-codex-capture';work.mkdir(parents=True);(self.root/'04-Index').mkdir()
        self.log=self.root/'rollout-fixture.jsonl';self.log.write_text(json.dumps({'type':'session_meta','payload':{'id':'fixture','cwd':str(self.root)}})+'\n')
        (work/'scope.json').write_text(json.dumps({'thread_id':'fixture','rollout_path':str(self.log)}))
        s=CodexCapture(self.root,'fixture');s.capture();s.close()
        self.cfg=self.root/'config.json';self.config={'enabled':True,'allowed_thread_ids':['fixture'],'allowed_project_paths':[str(self.root)],'journal_path':str(self.log),'auto_archive':False,'publish_registry':False}
        self.cfg.write_text(json.dumps(self.config));self.e=EventEngine(self.root,self.cfg);self.e.activate()
    def tearDown(self):self.e.close();self.temp.cleanup()
    def append(self,id,text):
        with self.log.open('a') as f:f.write(json.dumps({'type':'response_item','payload':{'type':'message','id':id,'role':'user','content':[{'type':'input_text','text':text}],'internal_chat_message_metadata_passthrough':{'turn_id':'turn'}}})+'\n')
    def test_real_staging_dedup_versions(self):
        self.append('u','原文\r\n俄文Я');self.assertEqual(self.e.tick()['eligible_messages'],1);self.assertEqual(self.e.tick()['eligible_messages'],0)
        self.append('u2','新增');self.e.tick();jobs=self.e.db.execute('SELECT * FROM e6_jobs').fetchall();self.assertEqual(len(jobs),2)
        envs=[json.loads(Path(j['payload_path']).read_text()) for j in jobs];self.assertEqual(envs[0]['input_id'],envs[1]['input_id']);self.assertEqual(envs[1]['revision'],2);self.assertEqual(len(envs[1]['messages']),2)
        self.assertFalse((self.root/'04-Index/ledger.sqlite3').exists());self.assertFalse((self.root/'03-Memory').exists())
    def test_scope_and_config_change_fail_closed(self):
        self.config['allowed_thread_ids']=[];self.cfg.write_text(json.dumps(self.config))
        with self.assertRaises(PermissionError):self.e.tick()
        with self.assertRaises(PermissionError):EventEngine(self.root,self.cfg)
    def test_archive_needs_runtime_gate(self):
        self.config['auto_archive']=True;self.cfg.write_text(json.dumps(self.config))
        with self.assertRaises(PermissionError):EventEngine(self.root,self.cfg)
    def test_excluded_message(self):
        self.e.close();self.config['excluded_message_ids']=[];self.cfg.write_text(json.dumps(self.config));self.e=EventEngine(self.root,self.cfg)
        self.append('u','keep');self.e.tick();mid=self.e.db.execute("SELECT id FROM messages WHERE role='user'").fetchone()[0]
        self.e.close();self.config['excluded_message_ids']=[mid];self.cfg.write_text(json.dumps(self.config));self.e=EventEngine(self.root,self.cfg)
        self.append('u','changed');self.assertEqual(self.e.tick()['eligible_messages'],0)
    def test_pending_recovery(self):
        self.append('u','recovery');original=self.e.drain;self.e.drain=lambda:(_ for _ in ()).throw(RuntimeError())
        with self.assertRaises(RuntimeError):self.e.tick()
        self.e.drain=original;self.e.tick();self.assertEqual(self.e.status()['jobs'],{'staged':1})
    def test_payload_tamper_preserved(self):
        self.append('u','evidence');original=self.e.drain;self.e.drain=lambda:None;self.e.tick();self.e.drain=original
        p=Path(self.e.db.execute('SELECT payload_path FROM e6_jobs').fetchone()[0]);p.write_text('{}')
        with self.assertRaises(RuntimeError):self.e.drain()
    def test_fictional_registry_closed_loop(self):
        for name in ['batch9','batch10-registry']:(self.root/'02-Processed'/name).mkdir()
        (self.root/'02-Processed/batch9/sync_config.json').write_text(json.dumps({'workspace_id':'11111111-1111-1111-1111-111111111111','root_page_id':'root'}))
        (self.root/'02-Processed/batch9/agent_guide_v2.md').write_text('fictional guide')
        (self.root/'02-Processed/batch10-registry/registry.json').write_text(json.dumps({'data_source_id':'22222222-2222-2222-2222-222222222222'}))
        self.e.api=FakeREST()
        for revision in [1,2]:
            env=json.loads((ROOT/f'examples/capture_fictional_v{revision}.json').read_text());env['source']['conversation_id']='fixture';self.e.enqueue(env);self.e.db.commit();self.e.drain();self.e.enqueue(env);self.e.db.commit();self.e.drain()
        self.assertEqual(self.e.api.creates,1);self.assertEqual(self.e.status()['jobs'],{'done':2});self.assertFalse((self.root/'03-Memory').exists())
    def test_source_replaced_stops(self):
        self.append('u','baseline');self.e.tick()
        replacement=self.log.with_suffix('.replacement');replacement.write_bytes(self.log.read_bytes());replacement.replace(self.log)
        with self.assertRaises(RuntimeError):self.e.tick()
    def test_source_edit_creates_same_input_new_version(self):
        self.append('u','old');self.e.tick();self.append('u','new');self.e.tick()
        payloads=[json.loads(Path(r[0]).read_text()) for r in self.e.db.execute('SELECT payload_path FROM e6_jobs ORDER BY rowid')]
        self.assertEqual([p['revision'] for p in payloads],[1,2]);self.assertEqual(payloads[0]['input_id'],payloads[1]['input_id'])
        self.assertEqual(payloads[0]['messages'][0]['text'],'old');self.assertEqual(payloads[1]['messages'][0]['text'],'new')
    @unittest.skipUnless(sys.platform=='darwin','kqueue')
    def test_actual_kqueue_trigger_and_stop(self):
        proc=subprocess.Popen([sys.executable,'-m','memory_engine.event_capture','watch',str(self.root),'--config',str(self.cfg),'--seconds','5'],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            line=proc.stdout.readline().strip()
            if line!='listener_ready':
                out,err=proc.communicate(timeout=3);self.fail(err)
            self.append('u','fictional kqueue event')
            deadline=time.monotonic()+3
            while time.monotonic()<deadline and not self.e.db.execute('SELECT 1 FROM e6_jobs').fetchone():time.sleep(.05)
            proc.send_signal(signal.SIGTERM);out,err=proc.communicate(timeout=3);self.assertEqual(proc.returncode,0,err)
            result=json.loads((self.root/'02-Processed/batch13-events/listener.json').read_text());self.assertGreaterEqual(result['metrics']['filesystem_events'],1);self.assertEqual(result['jobs'],{'staged':1});self.assertEqual(result['status'],'stopped')
        finally:
            if proc.poll() is None:proc.kill();proc.communicate()
if __name__=='__main__':unittest.main()
