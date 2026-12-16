import copy, json, subprocess, sys, tempfile, unittest, zipfile, sqlite3, hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
RAW='  虚构试验站：请保留空格与换行！\r\n\n代码：```\n终点  '
def fixture():
    def msg(id,role,parts): return {'id':id,'author':{'role':role},'create_time':1700000000,'content':{'content_type':'multimodal_text','parts':parts}}
    def node(id,parent,children,message): return {'id':id,'parent':parent,'children':children,'message':message}
    return {'id':'fiction-conv','title':'虚构测试｜琥珀云站','current_node':'b2','mapping':{
        'root':node('root',None,['u1'],None),
        'u1':node('u1','root',['a1','a2'],msg('m-user-1','user',[RAW,{'content_type':'image_asset_pointer','asset_pointer':'file-service://fiction-img'}])),
        'a1':node('a1','u1',['b1'],msg('m-ai-1','assistant',['虚构回复旧分支'])),
        'a2':node('a2','u1',['b2'],msg('m-ai-2','assistant',['虚构回复新分支'])),
        'b1':node('b1','a1',[],msg('m-user-2','user',['这是另一个分支。'])),
        'b2':node('b2','a2',[],msg('m-user-3','user',['这是当前分支。']))}}

class EngineTests(unittest.TestCase):
    def setUp(self): self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name); self.work=self.base/'private'
    def tearDown(self): self.tmp.cleanup()
    def runcli(self,*args,code=0):
        p=subprocess.run([sys.executable,'-m','memory_engine',*map(str,args)],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr+'\n'+p.stdout); return json.loads(p.stdout) if p.stdout else None
    def save(self,c,name='conversations.json'): p=self.base/name; p.write_text(json.dumps(c,ensure_ascii=False),encoding='utf-8'); return p
    def read(self,name): return [json.loads(l) for l in (self.work/'processed'/name).read_text(encoding='utf-8').splitlines()]
    def imp(self,p,*args,code=0): return self.runcli('import',p,'--workdir',self.work,*args,code=code)
    def test_zip_original_bytes_branches_and_assets(self):
        p=self.base/'archive.zip'
        with zipfile.ZipFile(p,'w') as z:
            z.writestr('nested/conversations-001.json',json.dumps([fixture()],ensure_ascii=False)); z.writestr('fiction-img.png',b'fictional-not-a-real-image'); z.writestr('../unsafe.txt',b'never extracted')
        h=hashlib.sha256(p.read_bytes()).hexdigest(); r=self.imp(p)
        self.assertEqual(r['user_node_versions'],3); self.assertEqual(r['user_attachment_references'],1)
        self.assertEqual(r['zip_other_members'],2); self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),h)
        v=next(v for v in self.read('message_versions.jsonl') if v['node_id']=='u1')
        self.assertEqual(v['parts'][0]['text'],RAW); self.assertEqual(v['attachments'][0]['asset_pointer'],'file-service://fiction-img')
        s=self.read('conversation_snapshots.jsonl')[0]; self.assertEqual(s['active_path'],['root','u1','a2','b2']); self.assertEqual(s['branch_points'],['u1']); self.assertFalse((self.base/'unsafe.txt').exists())
        md=next((self.work/'memory').glob('*.md')).read_bytes().decode(); self.assertIn(RAW,md); self.assertNotIn('虚构回复旧分支',md)
    def test_idempotent_and_rebuild(self):
        p=self.save([fixture()]); a=self.imp(p); b=self.imp(p)
        self.assertEqual(a['node_versions'],b['node_versions']); self.assertEqual(b['run'][0]['new_node_versions'],0); self.assertEqual(b['run'][0]['new_snapshots'],0)
        before=(self.work/'processed'/'message_versions.jsonl').read_bytes(); self.runcli('report','--workdir',self.work); self.assertEqual(before,(self.work/'processed'/'message_versions.jsonl').read_bytes())
    def test_edits_keep_original_and_new(self):
        c=fixture(); self.imp(self.save([c])); c['mapping']['u1']['message']['content']['parts'][0]='虚构更正：新文字'; r=self.imp(self.save([c],'second.json'))
        texts=[v['parts'][0]['text'] for v in self.read('message_versions.jsonl') if v['node_id']=='u1']; self.assertCountEqual(texts,[RAW,'虚构更正：新文字']); self.assertEqual(r['snapshots'],2); self.assertEqual(r['run'][0]['new_node_versions'],1)
    def test_identical_text_distinct_nodes_not_deleted(self):
        c=fixture(); c['mapping']['b1']['message']['content']['parts']=['重复但独立发送']; c['mapping']['b2']['message']['content']['parts']=['重复但独立发送']; self.imp(self.save([c])); self.assertEqual(sum(v.get('parts',[{}])[0].get('text')=='重复但独立发送' for v in self.read('message_versions.jsonl') if v.get('parts')),2)
    def test_credentials_and_exclusion(self):
        c=fixture(); c['mapping']['b1']['message']['content']['parts']=['密码：FICTION-ONLY-123']; c['mapping']['b2']['message']['content']['parts']=['explicitly excluded fictional text']; p=self.save([c]); r=self.imp(p,'--exclude-message-id','m-user-3'); self.assertEqual(r['issue_counts']['credential_candidate'],1); self.assertEqual(r['issue_counts']['excluded_text'],1)
        for f in self.work.rglob('*'):
            if f.is_file(): self.assertNotIn(b'FICTION-ONLY-123',f.read_bytes()); self.assertNotIn(b'explicitly excluded fictional text',f.read_bytes())
        self.imp(p,code=1)
    def test_unsupported_shapes_are_reported(self):
        p=self.save({'wrong':[]}); r=self.imp(p,code=2); self.assertEqual(r['issue_counts']['unreadable_or_unsupported_json'],1)
    def test_missing_ids_and_invalid_branch(self):
        c=fixture(); c['current_node']='missing'; r=self.imp(self.save([c,{'mapping':{}}]),code=2); self.assertEqual(r['issue_counts']['invalid_current_path'],1); self.assertEqual(r['issue_counts']['missing_conversation_id'],1)
    def test_multi_shard_zip(self):
        c=fixture(); d=copy.deepcopy(c); d['id']='fiction-conv2'; p=self.base/'shards.zip'
        with zipfile.ZipFile(p,'w') as z:
            z.writestr('conversations-001.json',json.dumps([c])); z.writestr('conversations-002.json',json.dumps({'conversations':[d]}))
        r=self.imp(p); self.assertEqual(r['conversations'],2); self.assertEqual(r['run'][0]['json_members'],2)
    def test_unknown_parts_reported(self):
        c=fixture(); c['mapping']['u1']['message']['content']['parts'].append({'content_type':'unknown','data':'not a recognized text part'}); r=self.imp(self.save([c])); self.assertEqual(r['issue_counts']['unsupported_part'],1)
    def test_repo_workdir_rejected(self):
        p=self.save([fixture()]); self.runcli('import',p,'--workdir',ROOT/'private',code=2)

if __name__=='__main__': unittest.main()
