"""Generate a completely fictional export ZIP, never actual personal data."""
import json, sys, zipfile
from pathlib import Path
if len(sys.argv)!=2: raise SystemExit('Usage: python3 examples/make_demo.py /path/to/demo.zip')
p=Path(sys.argv[1]).expanduser(); p.parent.mkdir(parents=True,exist_ok=True)
if p.exists(): raise SystemExit('Refusing to overwrite an existing file')
def node(id,parent,children,role=None,text=None):
    return {'id':id,'parent':parent,'children':children,'message':None if role is None else {'id':'msg-'+id,'author':{'role':role},'create_time':1700000000,'content':{'content_type':'text','parts':text}}}
c={'id':'demo-fiction-001','title':'【虚构】纸鸢云站','current_node':'new','mapping':{'root':node('root',None,['ask']),'ask':node('ask','root',['old','new'],'user',['这是虚构测试。\n请完整保留原文！  ',{'content_type':'image_asset_pointer','asset_pointer':'file-service://fiction-image'}]),'old':node('old','ask',[],'assistant',['旧版虚构回复']),'new':node('new','ask',[],'assistant',['新版虚构回复'])}}
with zipfile.ZipFile(p,'x',compression=zipfile.ZIP_DEFLATED) as z:
    z.writestr('conversations.json',json.dumps([c],ensure_ascii=False)); z.writestr('attachments/fiction-image.txt','Fictional attachment placeholder; no real image.')
print(p)
