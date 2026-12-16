"""Scoped Notion REST runner. Preview by default; writes require an approved plan-bound scope."""
import argparse, hashlib, json, os, random, sqlite3, time, urllib.error, urllib.request
from pathlib import Path
from .notion_plan import digest, split_exact, jsonwrite, LINK, link_target
from .image_policy import active, require_export_context

class UncertainWrite(RuntimeError): pass
class ScopeError(RuntimeError): pass

def authorized(plan, approval):
 if approval.get('approved') is not True:raise ScopeError('No explicit approved scope')
 if approval.get('plan_hash')!=plan['plan_hash'] or approval.get('workspace_id')!=plan['workspace_id']:raise ScopeError('Plan/workspace changed')
 scope=set(approval.get('page_ids',[]));known={p['id'] for p in plan['pages']}
 if not scope or not scope<=known:raise ScopeError('Invalid/empty page scope')
 return scope

def rich(text,url=None):
 result={'type':'text','text':{'content':text}}
 if url:result['text']['link']={'url':url}
 return result
def paragraph(text):return {'object':'block','type':'paragraph','paragraph':{'rich_text':[rich(text)]}}
def rich_chunks(text,limit=1800):
 part=[];n=0
 for c in text:
  size=2 if ord(c)>0xffff else 1
  if n+size>limit:yield ''.join(part);part=[];n=0
  part.append(c);n+=size
 if part:yield ''.join(part)
def plain(block):
 t=block['type'];return ''.join(x.get('plain_text',x.get('text',{}).get('content','')) for x in block[t].get('rich_text',[]))
def content_hash(blocks):
 spans=[]
 for b in blocks:
  for x in b[b['type']].get('rich_text',[]):
   t=x.get('plain_text',x.get('text',{}).get('content',''));url=(x.get('text',{}).get('link') or {}).get('url') or x.get('href')
   if spans and spans[-1][1]==url:spans[-1][0]+=t
   else:spans.append([t,url])
 return digest(json.dumps(spans,ensure_ascii=False))
def marker(uid, revision):return 'PME:'+digest(uid)[:20]+':'+revision[:20]
def operation(uid,revision,title,children):
 tag=marker(uid,revision)
 return {'uid':uid,'revision':revision,'tag':tag,'plain_hash':content_hash(children),
         'block':{'object':'block','type':'toggle','toggle':{'rich_text':[rich((title[:130]+' · '+tag))],'children':children}}}
def body_children(unit,ids,allow_deferred):
 # Exact source messages/OCR/attachments stay literal; generated navigation gets real rich-text links.
 kinds={'global_index','category_index','navigation','topic_index','topic_memory','conversation_reference_view','readable_branch_source','readable_branch_paths'}
 if unit.get('kind') not in kinds:return [paragraph(x) for x in rich_chunks(unit['text'])] or [paragraph('')]
 tokens=[];end=0
 lookup={x['target']:x for x in unit['links']}
 for m in LINK.finditer(unit['text']):
  tokens.extend(rich(x) for x in rich_chunks(unit['text'][end:m.start()]))
  original=m.group(2) or m.group(3);target=link_target(unit['path'],original);match=lookup.get(target)
  url=None;label=m.group(1)
  if match:
   targets=match.get('page_ids',[])
   if targets and targets[0] in ids:url='https://www.notion.so/'+ids[targets[0]].replace('-','')
   elif match.get('local_only'):label+='〔本地技术台账，未迁移〕'
   elif allow_deferred:label+='〔待后续迁移〕'
   else:raise ScopeError('Unresolved body link')
  elif original.startswith(('https://','http://')) and len(original)<=2000:url=original
  else:label+='〔来源定位见关联索引〕'
  tokens.extend(rich(x,url) for x in rich_chunks(label));end=m.end()
 tokens.extend(rich(x) for x in rich_chunks(unit['text'][end:]))
 return [{'object':'block','type':'paragraph','paragraph':{'rich_text':tokens[i:i+50]}} for i in range(0,len(tokens),50)] or [paragraph('')]
def operations(page,ids,allow_deferred=False):
 ops=[]
 for u in page['units']:
  # Paragraph text is literal: no Markdown parser is allowed to rewrite user originals.
  body=body_children(u,ids,allow_deferred)
  body_revision=digest(json.dumps(body,ensure_ascii=False,sort_keys=True))
  ops.append(operation(u['id']+':body',body_revision,Path(u['relative_path']).name+' / '+str(u['part']+1),body))
  nav=[];seen=set()
  for link in u['links']:
   if link.get('local_only'):
    nav.append(rich('本地技术台账未迁移：'+link['label'][:300]+'\n'));continue
   for pid in link.get('page_ids',[]):
    if pid in seen:continue
    seen.add(pid)
    if pid in ids:nav.append(rich(link['label'][:300]+'\n','https://www.notion.so/'+ids[pid].replace('-','')))
    elif allow_deferred:nav.append(rich('待后续迁移：'+link['label'][:300]+'\n'))
    else:raise ScopeError('Unresolved Notion target '+pid)
  if nav:
   children=[{'object':'block','type':'paragraph','paragraph':{'rich_text':nav[i:i+80]}} for i in range(0,len(nav),80)]
   rev=digest(json.dumps(children,ensure_ascii=False,sort_keys=True));ops.append(operation(u['id']+':links',rev,'可点击来源与关联',children))
 return ops

def batches(ops,max_bytes=350000):
 batch=[];blocks=0
 for op in ops:
  n=1+len(op['block']['toggle']['children']);candidate=batch+[op]
  size=len(json.dumps({'children':[o['block'] for o in candidate]},ensure_ascii=False).encode())
  if batch and (len(candidate)>80 or blocks+n>900 or size>max_bytes):yield batch;batch=[];blocks=0
  if len(json.dumps(op['block'],ensure_ascii=False).encode())>max_bytes:raise ValueError('One operation exceeds safe request size')
  batch.append(op);blocks+=n
 if batch:yield batch

class REST:
 def __init__(self,token,interval=.36,sleep=time.sleep):
  self.token=token;self.interval=interval;self.sleep=sleep;self.last=0;self.parent_cache={}
 def request(self,method,path,data=None):
  for attempt in range(6):
   self.sleep(max(0,self.interval-(time.monotonic()-self.last)));self.last=time.monotonic()
   req=urllib.request.Request('https://api.notion.com/v1/'+path,data=None if data is None else json.dumps(data,ensure_ascii=False).encode(),method=method,headers={'Authorization':'Bearer '+self.token,'Notion-Version':'2026-12-01','Content-Type':'application/json'})
   try:
    with urllib.request.urlopen(req,timeout=90) as response:return json.load(response)
   except urllib.error.HTTPError as e:
    try:detail=json.loads(e.read())
    except Exception:detail={}
    blocked=detail.get('additional_data',{}).get('rate_limit_reason')=='public_api_request_blocked'
    if not blocked and (e.code in (429,529) or method=='GET' and e.code in (500,502,503,504)) and attempt<5:
     delay=float(e.headers.get('Retry-After') or min(2**attempt,30))+random.random()/4
     while delay>0:step=min(delay,30);self.sleep(step);delay-=step
     continue
    if method!='GET' and e.code>=500:raise UncertainWrite('Write outcome unknown; reconcile remote markers before resuming') from None
    raise RuntimeError('Notion HTTP '+str(e.code)+' '+str(detail.get('code',''))) from None
   except (urllib.error.URLError,TimeoutError,OSError):
    if method!='GET':raise UncertainWrite('Write transport interrupted; do not blindly retry') from None
    if attempt==5:raise RuntimeError('Notion read transport failed') from None
    self.sleep(min(2**attempt,30))
 def children(self,parent):
  out=[];cursor=None
  while True:
   page=self.request('GET','blocks/'+parent+'/children?page_size=100'+('&start_cursor='+cursor if cursor else ''));out+=page['results']
   if not page.get('has_more'):return out
   cursor=page['next_cursor']
 def create_page(self,parent,title):return self.request('POST','pages',{'parent':{'page_id':parent},'properties':{'title':{'type':'title','title':[rich(title)]}}})
 def append(self,parent,ops):return self.request('PATCH','blocks/'+parent+'/children',{'children':[op['block'] for op in ops]})
 def preflight(self,plan,approval):
  me=self.request('GET','users/me');bot=me.get('bot',{});actual=bot.get('workspace_id')
  if actual:
   if actual.replace('-','')!=plan['workspace_id'].replace('-',''):raise ScopeError('REST workspace mismatch')
  elif not (approval.get('rest_bot_id')==me.get('id') and approval.get('rest_workspace_verified') is True):
   raise ScopeError('REST did not expose workspace ID; bind this bot to a fresh verified MCP workspace attestation first')
  self.request('GET','pages/'+plan['targets']['root_page_id'])

