import copy,json,tempfile,unittest
from pathlib import Path
from memory_engine.capture import CaptureStore
from memory_engine.capture_protocol import prepare,load_input
from memory_engine.incremental_store import sha
ROOT=Path(__file__).resolve().parents[1]
class CaptureTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.store=CaptureStore(self.root)
  self.v1=json.loads((ROOT/'examples/capture_fictional_v1.json').read_text());self.v2=json.loads((ROOT/'examples/capture_fictional_v2.json').read_text())
 def tearDown(self):self.store.close();self.tmp.cleanup()
 def test_capture_provenance_preserved(self):
  d=copy.deepcopy(self.v1);d['messages'][0].update(source_message_ids=['actual-source-id'],source_turn_id='actual-turn',source_order=0,relationship_status='not_exposed')
  result=self.store.apply(d);env=self.store.existing(result['memory_id'])[1]
  self.assertEqual(env['messages'][0]['source_message_ids'],['actual-source-id'])
  self.assertIn('actual-source-id','\n'.join(self.store.revision_text(env)))
 def test_original_and_branches(self):
  out=self.store.apply(self.v1);row,env=self.store.existing(out['memory_id'])
  originals={m['id']:m for m in self.v1['messages']}
  for m in env['messages']:
   if m.get('text_path'):self.assertEqual(Path(m['text_path']).read_bytes().decode(),originals[m['id']]['text'])
  self.assertEqual(next(m for m in env['messages'] if m['id']=='u2')['branch_id'],'alternative')
  self.assertFalse(next(m for m in env['messages'] if m['id']=='hidden1')['text_path'])
 def test_dedup(self):
  a=self.store.apply(self.v1);self.assertEqual(self.store.apply(self.v1)['status'],'unchanged');self.assertEqual(self.store.status()['versions'],1)
  d=copy.deepcopy(self.v1);d['input_id']='different-entry';self.store.apply(d)
  self.assertEqual(len(list((self.store.work/'test_blobs').glob('*.txt'))),3)
 def test_alias_and_correction(self):
  self.store.apply(self.v1);self.store.apply(self.v2)
  self.assertEqual(self.store.resolve_alias('小岚')['entity_ids'],['fictional:person-lin'])
  self.assertEqual(self.store.db.execute('select claim_id from c4_current').fetchone()[0],'fictional:color-v2')
  self.assertEqual(self.store.db.execute("select status from c4_claims where claim_id='fictional:color-v1'").fetchone()[0],'superseded')
 def test_images_labels_and_persistence(self):
  out=self.store.apply(self.v1);env=self.store.existing(out['memory_id'])[1]
  self.assertEqual(env['images'][1]['ai_extraction']['kind'],'historical_ai_analysis_not_transcription')
  self.assertNotIn('FICTIONAL_HIDDEN_CONTENT_NOT_FOR_MEMORY',self.store.revision_text(env).__str__())
 def test_exclusion_and_no_resurrection(self):
  d=copy.deepcopy(self.v1);d['images'][0]['policy']['decision']='exclude'
  d['images'][0]['transcription']='EXCLUDED_IMAGE_SENTINEL';d['messages'][1]['text']='EXCLUDED_AI_SENTINEL';d['images'][1].pop('ai_extraction')
  out=self.store.apply(d);env=self.store.existing(out['memory_id'])[1]
  self.assertEqual(env['messages'][0]['disposition'],'retained')
  serialized=json.dumps(env,ensure_ascii=False)+''.join(self.store.revision_text(env))
  self.assertNotIn('EXCLUDED_IMAGE_SENTINEL',serialized);self.assertNotIn('EXCLUDED_AI_SENTINEL',serialized)
 def test_unknown_image_held(self):
  self.v1['images'][0]['policy']['reviewed']=False;env=prepare(self.v1)
  self.assertEqual(env['images'][0]['decision'],'review');self.assertNotIn('transcription',env['images'][0])
 def test_real_requires_authorization(self):
  self.v1['fictional']=False
  with self.assertRaises(PermissionError):self.store.apply(self.v1)
  self.assertFalse((self.root/'03-Memory').exists())
 def test_credentials_not_persisted(self):
  self.v1['messages'][0]['text']='ntn_'+'x'*30
  with self.assertRaises(PermissionError):self.store.apply(self.v1)
  self.assertEqual(self.store.status()['versions'],0)
 def test_revision_conflict_and_local_edits(self):
  result=self.store.apply(self.v1);env=self.store.existing(result['memory_id'])[1]
  self.v1['title']='changed same revision';self.assertEqual(self.store.apply(self.v1)['status'],'conflict')
  path=Path(env['messages'][0]['text_path']);path.write_text('LOCAL EDIT')
  self.assertEqual(self.store.apply(self.v2)['status'],'conflict');self.assertEqual(path.read_text(),'LOCAL EDIT')
 def test_md_mcp_exact(self):
  d=copy.deepcopy(self.v1);d['images']=[];d['claims']=[];d['entities']=[];m=d.pop('messages')[0];m.pop('text');d['markdown_message']=m
  p=self.root/'input.md';raw='第一行\r\n第二行，Я。\n';p.write_bytes(('```memory-meta\n'+json.dumps(d,ensure_ascii=False)+'\n```\n'+raw).encode())
  self.assertEqual(load_input(p)['messages'][0]['text'],raw)
  p=self.root/'mcp.json';p.write_text(json.dumps({'structuredContent':{'memory_input':self.v1}}));self.assertEqual(prepare(load_input(p))['memory_id'],prepare(self.v1)['memory_id'])
 def test_bad_graph_hash_and_claim(self):
  self.v1['messages'][0]['parents']=['a1']
  with self.assertRaises(ValueError):prepare(self.v1)
  self.v1['messages'][0]['parents']=[];self.v1['messages'][0]['content_hash']='wrong'
  with self.assertRaises(ValueError):prepare(self.v1)
  with self.assertRaises(ValueError):self.store.apply(self.v2)
 def test_ai_not_fact(self):
  c=self.v1['claims'][0];c['evidence']={'message_id':'a1','quote':'账单文字为金额125.50元'};c['value']='125.50'
  self.store.apply(self.v1);self.assertEqual(self.store.db.execute('select count(*) from c4_current').fetchone()[0],0)
 def test_p2_quoted_ai_full(self):
  self.v1['priority']='P2';self.v1['messages'][0]['quoted_ai_ids']=['a1']
  out=self.store.apply(self.v1);env=self.store.existing(out['memory_id'])[1]
  self.assertIn(self.v1['messages'][1]['text'],'\n'.join(self.store.revision_text(env)))
 def test_ambiguous_alias_not_merged(self):
  self.store.apply(self.v1);self.store.db.execute('insert into c4_aliases values (?,?,?,?,?)',('fictional','different-person','小岚','global','{}'));self.store.db.commit()
  self.assertEqual(self.store.resolve_alias('小岚')['status'],'ambiguous')
 def test_later_correction_expands_p2_ai(self):
  d=copy.deepcopy(self.v1);d['priority']='P2';d['images']=[];d['messages'][1].pop('image_refs');d['messages'][1]['text']='第一段。\n\n必要的完整第二段。'
  out=self.store.apply(d);old=self.store.existing(out['memory_id'])[1]
  second=copy.deepcopy(self.v2);second['priority']='P2';self.store.apply(second);new=self.store.existing(out['memory_id'])[1]
  self.assertIn('必要的完整第二段。','\n'.join(self.store.revision_text(new,old)))
 def test_changed_policy_hides_previous_ai_link(self):
  out=self.store.apply(self.v1);d=copy.deepcopy(self.v1);d['revision']=2;d['images'][0]['policy']['decision']='exclude'
  self.store.apply(d);env=self.store.existing(out['memory_id'])[1]
  self.assertIsNone(next(m for m in env['messages'] if m['id']=='a1')['text_path'])
 def test_test_files_isolated(self):
  self.store.apply(self.v1);self.assertFalse((self.root/'03-Memory').exists())
if __name__=='__main__':unittest.main()
