"""Platform-neutral, explicit memory submission protocol 0.4; no collectors."""
import copy
import json
import re
from pathlib import Path
from .incremental_store import CATEGORIES, canonical, fingerprint, sha, EXTRA_SECRET
from .cli import SECRET
from . import image_policy

VERSION='0.4'
KINDS={'confirmed_fact','user_reported','ai_analysis','speculation','correction'}
HIDDEN={'thoughts','reasoning_recap','reasoning','analysis'}

def load_input(path):
    # Decode bytes directly: preserve CR/LF in literal Markdown text.
    text=Path(path).read_bytes().decode('utf-8')
    if Path(path).suffix.lower() in ('.md','.markdown'):
        match=re.fullmatch(r'```memory-meta\r?\n(.*?)\r?\n```\r?\n([\s\S]*)',text,re.S)
        if not match:raise ValueError('Markdown requires a memory-meta JSON fence followed by one exact user body')
        data=json.loads(match.group(1));message=data.pop('markdown_message')
        if message['role']!='user':raise ValueError('Plain Markdown body must be explicit user text; use JSON for multiple roles')
        message['text']=match.group(2);data['messages']=[message];return data
    data=json.loads(text)
    # MCP structuredContent contains this protocol, not arbitrary provider-specific responses.
    return data['structuredContent']['memory_input'] if 'structuredContent' in data else data

def required_str(value,name):
    if not isinstance(value,str) or not value:raise ValueError(name+' must be a nonempty string')
    return value

def validate(data):
    if data.get('schema_version')!=VERSION:raise ValueError('schema_version must be 0.4')
    required_str(data.get('input_id'),'input_id');required_str(data.get('title'),'title')
    if type(data.get('fictional')) is not bool:raise ValueError('fictional must be explicit')
    if type(data.get('revision')) is not int or data['revision']<1:raise ValueError('revision must be a positive integer')
    source=data['source'];required_str(source.get('platform'),'platform');required_str(source.get('conversation_id'),'conversation_id')
    if not isinstance(data.get('messages'),list) or not data['messages']:raise ValueError('messages required')
    for key in ('images','entities','claims','topics','projects','related_memory_ids'):
        if not isinstance(data.get(key,[]),list):raise ValueError(key+' must be an array')
    for claim in data.get('claims',[]):
        for field in ('id','entity_id','predicate'):required_str(claim.get(field),'claim '+field)
        if 'value' not in claim:raise ValueError('claim value required')
        if claim.get('context','conversation') not in ('conversation','global'):raise ValueError('invalid claim context')
    seen=set()
    for m in data['messages']:
        required_str(m.get('id'),'message id')
        if m['id'] in seen:raise ValueError('duplicate message id within input')
        seen.add(m['id'])
        if m.get('role') not in ('user','assistant','tool','system'):raise ValueError('invalid role')
        if not isinstance(m.get('text'),str):raise ValueError('text must be exact string')
        if 'time' not in m or (m['time'] is not None and not isinstance(m['time'],str)):raise ValueError('time is ISO8601/source string or explicit null')
        if not isinstance(m.get('parents',[]),list):raise ValueError('parents must be a list')
        if any(not isinstance(p,str) for p in m.get('parents',[])):raise ValueError('parent IDs must be strings')
        if m.get('content_hash') and m['content_hash']!=sha(m['text']):raise ValueError('source text hash mismatch')
    byid={m['id']:m for m in data['messages']};visiting=set();done=set()
    def visit(mid):
        if mid in visiting:raise ValueError('cyclic branch graph')
        if mid in done or mid not in byid:return
        visiting.add(mid)
        for p in byid[mid].get('parents',[]):visit(p)
        visiting.remove(mid);done.add(mid)
    for mid in byid:visit(mid)
    imageids=[x['id'] for x in data.get('images',[])]
    if len(set(imageids))!=len(imageids):raise ValueError('duplicate image reference id')
    for m in data['messages']:
        if any(x not in imageids for x in m.get('image_refs',[])):raise ValueError('unknown image reference')
    if data.get('priority') not in (None,'P0','P1','P2'):raise ValueError('invalid priority')
    if data.get('category') not in (None,*CATEGORIES):raise ValueError('invalid category')
    if data.get('content_hash') and data['content_hash']!=fingerprint({k:v for k,v in data.items() if k!='content_hash'}):raise ValueError('input hash mismatch')
    return data

def evidence(item,messages,roles=None):
    e=item.get('evidence',{});m=messages.get(e.get('message_id'))
    return bool(m and e.get('quote') and e['quote'] in m['text'] and (roles is None or m['role'] in roles))

def prepare(data):
    validate(data)
    # Entire payload is held before persistence if it contains a credential candidate.
    if SECRET.search(canonical(data)) or EXTRA_SECRET.search(canonical(data)):raise PermissionError('credential_candidate: no payload persisted')
    source=data['source'];scope=fingerprint([source['platform'],source['conversation_id'],data['fictional']])
    mid=('fictional:' if data['fictional'] else 'memory:')+'capture:'+fingerprint([scope,data['input_id']])[:32]
    originals={m['id']:m for m in data['messages']};images=[];decisions={};issues=[]
    cfg=image_policy.config()
    for im in data.get('images',[]):
        parent=originals.get(im.get('message_id'))
        if not parent or parent['role']!='user':raise ValueError('image must reference an included user message')
        decision=im.get('policy',{}).get('decision','review')
        if decision not in ('eligible','exclude','review'):raise ValueError('invalid image policy')
        context=im.get('policy',{}).get('evidence',{}).get('quote','')
        heuristic,_=image_policy.classify('',context,'',im.get('filename',''),[],cfg)
        if decision=='eligible' and (not evidence(im.get('policy',{}),originals,{'user'}) or not im.get('policy',{}).get('reviewed')):decision='review'
        if decision=='eligible' and heuristic=='exclude':decision='review'
        decisions[im['id']]=decision
        # Excluded derivatives have machine metadata only, never their text/filename/descriptions.
        image={'id':im['id'],'message_id':im['message_id'],'content_hash':im.get('content_hash'),'decision':decision,'occurrence_id':'c4:'+fingerprint([mid,im['id']]),'policy_hash':fingerprint(cfg)}
        if decision=='eligible':
            image.update({k:copy.deepcopy(im[k]) for k in ['source_url','transcription','ai_extraction','uncertainties','order'] if k in im})
            if image.get('ai_extraction'):
                extraction=image['ai_extraction'];anchor=originals.get(extraction.get('message_id'))
                if not anchor or anchor['role']!='assistant' or anchor.get('content_type') in HIDDEN or not extraction.get('quote') or extraction['quote'] not in anchor['text']:
                    raise ValueError('image AI extraction needs an exact visible AI evidence quote')
                extraction['kind']='historical_ai_analysis_not_transcription'
            if not image.get('transcription') and not image.get('ai_extraction'):issues.append('image_text_missing:'+im['id'])
        else:issues.append('image_'+decision+':'+im['id'])
        images.append(image)
    messages=[];allowed={}
    for m in data['messages']:
        meta={k:copy.deepcopy(m[k]) for k in ('id','role','time','parents','branch_id','source_url','content_type','image_refs','quoted_ai_ids','source_turn_id','source_order','source_message_ids','relationship_status') if k in m};meta.setdefault('parents',[])
        reason=None
        if m.get('excluded'):reason='explicit_exclusion'
        elif m.get('content_type') in HIDDEN or m['role'] in ('tool','system') or m.get('visible') is False:reason='non_user_visible_metadata_only'
        elif m['role']=='assistant' and any(decisions[x]!='eligible' for x in m.get('image_refs',[])):reason='excluded_or_pending_image_derivative'
        if reason:meta.update(disposition=reason,content_hash=sha(m['text']));issues.append(reason+':'+m['id'])
        else:
            meta.update(text=m['text'],content_hash=sha(m['text']),disposition='retained')
            if m.get('summary') and m['role']=='assistant':meta['summary']={'text':m['summary'],'kind':'submitted_ai_summary_not_original'}
            messages.append(meta);allowed[m['id']]=meta;continue
        messages.append(meta)
    # AI extracts cannot resurrect a filtered reply, even via a different reference.
    for im in images:
        if im.get('ai_extraction') and im['ai_extraction']['message_id'] not in allowed:
            del im['ai_extraction'];issues.append('image_ai_source_filtered:'+im['id'])
    entities=[]
    for entity in data.get('entities',[]):
        required_str(entity.get('id'),'entity id');required_str(entity.get('name'),'entity name')
        aliases=[]
        for a in entity.get('aliases',[]):
            if not evidence(a,allowed,{'user'}):issues.append('alias_evidence_unverified');continue
            if a.get('scope') not in ('global','conversation'):raise ValueError('alias scope required')
            quote=a['evidence']['quote']
            if a['alias'] not in quote or entity['name'] not in quote:issues.append('alias_names_not_in_evidence');continue
            if len(a['alias'])==1 and a['scope']!='conversation':issues.append('single_character_alias_requires_context');continue
            aliases.append(copy.deepcopy(a))
        entities.append({'id':entity['id'],'name':entity['name'],'aliases':aliases})
    claims=[]
    for claim in data.get('claims',[]):
        required_str(claim.get('id'),'claim id');kind=claim.get('kind')
        if kind not in KINDS:raise ValueError('invalid claim kind')
        if not evidence(claim,allowed):issues.append('claim_evidence_unverified:'+claim['id']);continue
        m=allowed[claim['evidence']['message_id']]
        if kind in ('confirmed_fact','correction') and (m['role']!='user' or not claim.get('user_confirmed') or str(claim['value']) not in claim['evidence']['quote']):
            issues.append('claim_confirmation_unverified:'+claim['id']);continue
        if kind=='user_reported' and m['role']!='user':raise ValueError('AI reply cannot become a user report')
        if kind=='correction' and not claim.get('supersedes'):raise ValueError('correction requires explicit target claim ID')
        claims.append(copy.deepcopy(claim))
    cat=data.get('category');priority=data.get('priority');usertext='\n'.join(m['text'] for m in messages if m.get('text') is not None and m['role']=='user')
    if not cat:
        cat=CATEGORIES[6] if any(c['kind']=='correction' for c in claims) else (CATEGORIES[1] if entities else CATEGORIES[3] if data.get('projects') else CATEGORIES[5])
        issues.append('classification_rule_based_not_semantic_review')
    if not priority:priority='P1' if cat in CATEGORIES[:4] or cat==CATEGORIES[6] else 'P2'

    out={'schema_version':VERSION,'memory_id':mid,'scope':scope,'input_id':data['input_id'],'revision':data['revision'],'fictional':data['fictional'],'title':data['title'],'source':copy.deepcopy(source),'category':cat,'priority':priority,'messages':messages,'images':images,'entities':entities,'claims':claims,'projects':data.get('projects',[]),'topics':data.get('topics',[]),'related_memory_ids':data.get('related_memory_ids',[]),'issues':issues,'authority':'local_candidate_until_registry_publication'}
    out['payload_hash']=fingerprint(out);return out
