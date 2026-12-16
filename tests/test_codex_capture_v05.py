import json,tempfile,unittest
from pathlib import Path
from memory_engine.codex_capture import CodexCapture,collect_mcp_pages
from memory_engine.incremental_store import sha
class CodexCaptureTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.work=self.root/'02-Processed/batch12-codex-capture';self.work.mkdir(parents=True);(self.root/'04-Index').mkdir()
  self.path=self.root/'rollout-test-thread.jsonl';self.records=[{'type':'session_meta','payload':{'id':'test-thread'}}];self.path.write_text(json.dumps(self.records[0])+'\n')
  (self.work/'scope.json').write_text(json.dumps({'thread_id':'test-thread','rollout_path':str(self.path)}));self.store=CodexCapture(self.root,'test-thread')
 def tearDown(self):self.store.close();self.temp.cleanup()
 def append(self,ident,text,role='user',extra=None):
  value={'type':'response_item','timestamp':'2026-12-13T00:00:00Z','ordinal':len(self.records),'payload':{'type':'message','id':ident,'role':role,'content':[{'type':'input_text' if role=='user' else 'output_text','text':text}],'phase':'final' if role=='assistant' else None,'internal_chat_message_metadata_passthrough':{'turn_id':'turn1','create_time':'2026-12-13T00:00:00Z'}}}
  if extra:value['payload'].update(extra)
  with self.path.open('a') as f:f.write(json.dumps(value)+'\n')
  self.records.append(value)
 def test_only_authorized_thread(self):
  with self.assertRaises(PermissionError):CodexCapture(self.root,'other-thread')
 def test_exact_and_incremental(self):
  self.append('u1','原文\r\n第二行，Я。');first=self.store.capture();cut=first['through_byte'];row=self.store.db.execute('select * from messages').fetchone()
  self.assertEqual(Path(row['text_path']).read_bytes().decode(),'原文\r\n第二行，Я。')
  self.store.counts.clear();repeat=self.store.capture(through_byte=cut);self.assertEqual(repeat['counts']['journal_bytes_read'],0);self.assertNotIn('added_messages',repeat['counts'])
  self.append('u2','新增消息');self.store.counts.clear();new=self.store.capture();self.assertEqual(new['counts']['added_messages'],1)
 def test_identical_text_distinct_ids(self):
  self.append('u1','继续');self.append('u2','继续');self.store.capture();self.assertEqual(self.store.status()['messages_by_role']['user'],2)
 def test_hidden_and_credentials(self):
  self.append('a1','HIDDEN',role='assistant',extra={'phase':'analysis'});self.append('u1','ntn_'+'x'*30);self.append('u2','普通原文');self.store.capture()
  self.assertEqual(self.store.status()['messages_by_role']['user'],1)
  for p in self.work.rglob('*'):
   if p.is_file():self.assertNotIn('ntn_'+'x'*30,p.read_text())
 def test_partial_line_checkpoint(self):
  self.append('u1','完整');self.store.capture();offset=json.loads(self.store.db.execute("select state from checkpoints where source='journal'").fetchone()[0])['offset']
  with self.path.open('ab') as f:f.write(b'{"type":')
  self.store.capture();self.assertEqual(json.loads(self.store.db.execute("select state from checkpoints where source='journal'").fetchone()[0])['offset'],offset)
 def test_modified_boundary_rejected(self):
  self.append('u1','before');self.store.capture();s=self.path.read_text();self.path.write_text(s.replace('before','AFTER!'))
  with self.assertRaises(RuntimeError):self.store.capture()
 def test_mcp_journal_match_and_real_ids(self):
  folder=self.work/'mcp';folder.mkdir();page={'thread_id':'test-thread','turns':[{'id':'turn1','startedAt':123,'items':[{'id':'ui-u1','type':'userMessage','text_parts':['相同原文'],'disposition':'retained'}]}]};(folder/'page-1.json').write_text(json.dumps(page));self.append('raw-u1','相同原文')
  result=self.store.capture(folder);self.assertEqual(result['messages_by_role']['user'],1);self.assertEqual(result['source_views'],{'journal':1,'mcp':1})
  env=json.loads((self.work/'input_v04.json').read_text());self.assertEqual(set(env['messages'][0]['source_message_ids']),{'ui-u1','raw-u1'});self.assertEqual(env['messages'][0]['parents'],[]);self.assertIsNone(env['messages'][0]['branch_id'])
 def test_final_answer_phase_is_visible(self):
  self.append('a1','用户可见的最终回复',role='assistant',extra={'phase':'final_answer'});self.store.capture()
  self.assertEqual(self.store.status()['messages_by_role']['assistant'],1)
 def test_mcp_pagination_filters_and_resumes(self):
  calls=[]
  def reader(**kwargs):
   calls.append(kwargs);self.assertEqual(kwargs['threadId'],'test-thread')
   if not kwargs.get('cursor'):return {'thread':{'id':'test-thread'},'page':{'hasMore':True,'nextCursor':'next'},'turns':[{'id':'t2','items':[{'type':'reasoning','id':'r','summary':['PRIVATE_NOT_PERSISTED']},{'type':'agentMessage','id':'a','phase':'final_answer','text':'可见回复'}]}]}
   return {'thread':{'id':'test-thread'},'page':{'hasMore':False},'turns':[{'id':'t1','items':[{'type':'userMessage','id':'u','content':[{'type':'text','text':'原文'}]}]}]}
  folder=self.work/'callback-pages';first=collect_mcp_pages(reader,'test-thread',folder,max_requests=1);self.assertFalse(first['complete'])
  second=collect_mcp_pages(reader,'test-thread',folder);self.assertTrue(second['complete']);self.assertEqual(len(calls),2)
  collect_mcp_pages(reader,'test-thread',folder);self.assertEqual(len(calls),2)
  self.assertNotIn('PRIVATE_NOT_PERSISTED',''.join(p.read_text() for p in folder.glob('*.json')))
 def test_preview_only(self):
  self.append('u1','测试');self.store.capture();self.assertFalse((self.root/'03-Memory').exists());self.assertFalse((self.root/'04-Index/ledger.sqlite3').exists())
 def test_source_revision_retained(self):
  self.append('u1','旧原文');self.store.capture();self.append('u1','编辑原文');self.store.counts.clear();self.store.capture();self.assertEqual(self.store.status()['versions'],2);self.assertEqual(self.store.counts['changed_messages'],1)
if __name__=='__main__':unittest.main()
