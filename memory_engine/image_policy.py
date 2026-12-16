"""Reference-scoped image exclusion. Never changes original messages or ZIP files."""
import collections,json,re,sqlite3,hashlib
from pathlib import Path
from . import cli

CONFIG=Path(__file__).with_name('image_memory_policy.json')
DDL='''
CREATE TABLE IF NOT EXISTS image_policy_versions(id TEXT PRIMARY KEY,config TEXT,created TEXT);
CREATE TABLE IF NOT EXISTS image_context_policy(occurrence_id TEXT,policy_id TEXT,decision TEXT,reason TEXT,PRIMARY KEY(occurrence_id,policy_id));
CREATE TABLE IF NOT EXISTS image_hash_policy(hash TEXT,policy_id TEXT,decision TEXT,eligible_contexts INTEGER,excluded_contexts INTEGER,review_contexts INTEGER,PRIMARY KEY(hash,policy_id));
CREATE TABLE IF NOT EXISTS image_derivative_filter(hash TEXT,version TEXT,policy_id TEXT,disposition TEXT,original_result_path TEXT,PRIMARY KEY(hash,version,policy_id));
'''

def config():return json.loads(CONFIG.read_text())
def active(db):
    r=db.execute("SELECT value FROM b2_meta WHERE key='active_image_policy'").fetchone()
    return r[0] if r else None

def classify(title,text,prior,filename,tags,cfg):
    flags=re.I
    domain=lambda s:bool(re.search(cfg['domain_regex'],s,flags))
    asset=lambda s:bool(re.search(cfg['strong_asset_regex'],s,flags))
    weak=lambda s:bool(re.search(cfg['weak_asset_regex'],s,flags))
    independent=bool(re.search(cfg['independent_regex'],text,flags))
    direct=domain(text) or asset(text)
    if independent and direct:return 'review','conflicting_current_context'
    if independent:return 'eligible','explicit_independent_current_discussion'
    if direct:return 'exclude','explicit_production_current_use'
    if domain(title):return 'exclude','production_conversation_context'
    if asset(filename):return 'exclude','explicit_production_asset_filename'
    if asset(prior) or domain(prior):return 'exclude','nearest_same_branch_production_context'
    if 'character_sheet' in tags and (weak(text) or weak(title) or '资产' in text):return 'exclude','existing_asset_classification_plus_context'
    if weak(title) or weak(text) or weak(filename):return 'review','weak_asset_evidence_only'
    return 'eligible','no_production_evidence_in_available_context'

def hash_decision(decisions):
    c=collections.Counter(decisions)
    if c['eligible']:return ('mixed' if c['exclude'] or c['review'] else 'eligible'),c
    if c['review'] or not c:return 'review',c
    return 'exclude',c

def eligible_hash(db,h):
    pid=active(db)
    if not pid:return True
    r=db.execute('SELECT decision FROM image_hash_policy WHERE hash=? AND policy_id=?',(h,pid)).fetchone()
    return bool(r and r[0] in ('eligible','mixed'))

def eligible_occurrence(db,occurrence):
    pid=active(db)
    if not pid:return True
    r=db.execute('SELECT decision FROM image_context_policy WHERE occurrence_id=? AND policy_id=?',(occurrence,pid)).fetchone()
    return bool(r and r[0]=='eligible')

def eligible_history(db,row):
    pid=active(db)
    if not pid:return True
    return bool(db.execute('SELECT 1 FROM image_occurrences o JOIN image_context_policy p ON p.occurrence_id=o.id AND p.policy_id=? WHERE o.reference_id=? AND o.source=? AND o.conversation=? AND p.decision=\'eligible\' AND (o.hash=? OR (o.hash IS NULL AND ? IS NULL))',(pid,row['reference_id'],row['source'],row['conversation'],row['hash'],row['hash'])).fetchone())

def require_export_context(db,occurrence_id,consumer):
    if consumer not in config()['consumers_require_policy']:raise ValueError('unregistered image consumer')
    if occurrence_id.startswith('c4:'):
        # Explicit V0.4 input decisions are reference-scoped and policy-version bound.
        from .incremental_store import fingerprint
        r=db.execute('SELECT decision,policy_hash FROM c4_image_policy WHERE occurrence_id=?',(occurrence_id,)).fetchone()
        if not r or r[0]!='eligible' or r[1]!=fingerprint(config()):raise PermissionError('new image reference excluded, stale or awaiting review')
        return True
    if not active(db):raise ValueError('image policy must be evaluated before export')
    if not eligible_occurrence(db,occurrence_id):raise PermissionError('image reference excluded or awaiting review')
    return True

def filter_markdown_refs(db,conversation,node,refs):
    # Ordinary non-image attachments are outside this policy's scope.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='b2_meta'").fetchone() or not active(db):return refs
    out=[]
    for ref in refs:
        values={str(ref[k]) for k in ('asset_pointer','file_id','id') if ref.get(k)}
        occurrences=[]
        for r in db.execute('SELECT * FROM attachment_refs WHERE conversation=? AND node=?',(conversation,node)):
            if r['ref'] not in values:continue
            rid=cli.digest(['reference',r['source'],r['member'],r['pointer']])
            occurrences.extend(db.execute('SELECT id FROM image_occurrences WHERE reference_id=?',(rid,)).fetchall())
        if occurrences:
            if any(eligible_occurrence(db,o[0]) for o in occurrences):out.append(ref)
        elif 'image' not in str(ref.get('content_type','')) and not str(ref.get('mime_type','')).startswith('image/'):
            out.append(ref)
    return out

def export_image_context(db,occurrence_id,consumer):
    require_export_context(db,occurrence_id,consumer)
    o=db.execute('SELECT * FROM image_occurrences WHERE id=?',(occurrence_id,)).fetchone()
    version=db.execute("SELECT value FROM b2_meta WHERE key='active_ocr_version'").fetchone()[0]
    j=db.execute('SELECT result_path,status FROM ocr_jobs WHERE hash=? AND version=?',(o['hash'],version)).fetchone()
    return {'occurrence_id':o['id'],'image_hash':o['hash'],'conversation':o['conversation'],'node':o['node'],'source':o['source'],'ocr_result_path':j['result_path'] if j else None,'ocr_status':j['status'] if j else 'image_missing','policy_id':active(db),'consumer':consumer,'history':[dict(r) for r in db.execute('SELECT * FROM image_history WHERE reference_id=? AND source=? AND conversation=?',(o['reference_id'],o['source'],o['conversation'])) if eligible_history(db,r)]}
