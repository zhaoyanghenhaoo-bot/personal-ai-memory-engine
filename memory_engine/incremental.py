"""V0.2 one-shot incremental sync: collectors -> versioned local store.

Notion writes, background loops, and historical archive traversal are not supported.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from .incremental_sources import (ReadOnlyNotion,mcp_envelopes,manual_envelopes,
                                 notion_id,rest_envelope,title_of,type_of)
from .incremental_store import MemoryStore,atomic,canonical,now,sha
from .notion_parallel import PooledREST


def header(page,source_id):
    value=rest_envelope(page,[],source_id);value['body']=None;return value


class RestCollector:
    def __init__(self,store,api):self.store=store;self.api=api;self.downloaded=0

    def discover(self):
        config=self.store.config
        identity=self.api.request('GET','users/me')
        actual=identity.get('bot',{}).get('workspace_id')
        if notion_id(actual)!=notion_id(config['workspace_id']):
            raise PermissionError('Token workspace identity not verified; no implicit PAT equivalence')
        # Root metadata is a pinned entry-point check, not an archive-content scan.
        root=self.api.request('GET','pages/'+config['root_page_id'])
        atomic(self.store.work/'rest_root_metadata.json',json.dumps(root,ensure_ascii=False,indent=2))
        database=self.api.request('GET','databases/'+config['database_id'])
        if not database.get('data_sources'):raise ValueError('Database has no accessible data sources')
        for source in database['data_sources']:
            source_id=source['id'];key='notion:rest:'+notion_id(source_id)
            schema=self.api.request('GET','data_sources/'+source_id)
            atomic(self.store.work/('rest_schema_'+notion_id(source_id)+'.json'),json.dumps(schema,ensure_ascii=False,indent=2))
            db=self.store.db;state=db.execute('SELECT * FROM i2_sources WHERE source_key=?',(key,)).fetchone()
            if state and state['status']=='scanning':
                lower,upper,cursor=state['lower_bound'],state['upper_bound'],state['cursor']
            else:
                upper=now();cursor=None;lower=None
                if state and state['watermark']:
                    lower=(datetime.fromisoformat(state['watermark'].replace('Z','+00:00'))-timedelta(seconds=config.get('lookback_seconds',600))).isoformat()
                db.execute('INSERT OR REPLACE INTO i2_sources VALUES (?,?,?,?,?,?)',
                           (key,state['watermark'] if state else None,None,lower,upper,'scanning'));db.commit()
            while True:
                filters=[{'timestamp':'last_edited_time','last_edited_time':{'on_or_before':upper}}]
                if lower:filters.append({'timestamp':'last_edited_time','last_edited_time':{'on_or_after':lower}})
                request={'page_size':100,'filter':{'and':filters},'sorts':[{'timestamp':'last_edited_time','direction':'ascending'}]}
                if cursor:request['start_cursor']=cursor
                result=self.api.request('POST','data_sources/'+source_id+'/query',request)
                for page in result['results']:
                    meta=header(page,source_id);record_key='notion:'+meta['external_id'];signature=self.store.metadata_hash(meta)
                    existing=db.execute('SELECT * FROM i2_records WHERE record_key=?',(record_key,)).fetchone()
                    classification=self.store.classification(meta)
                    if classification in ('isolated_test','excluded','archived_source','credential_candidate'):
                        self.store.apply(meta);continue
                    if existing and existing['meta_hash']==signature and existing['status'] not in ('staged','error','missing_body'):
                        self.store.counters['metadata_unchanged']+=1;continue
                    queued=db.execute('SELECT * FROM i2_queue WHERE record_key=?',(record_key,)).fetchone()
                    if queued and queued['meta_hash']==signature and queued['status'] not in ('done','conflict'):
                        continue
                    db.execute('INSERT OR REPLACE INTO i2_queue VALUES (?,?,?,?,?,NULL)',
                               (record_key,key,canonical({'page':page,'source_id':source_id}),signature,'pending'))
                cursor=result.get('next_cursor')
                if result.get('has_more') and not cursor:raise ValueError('Missing query cursor')
                if result.get('has_more'):
                    db.execute('UPDATE i2_sources SET cursor=? WHERE source_key=?',(cursor,key))
                else:
                    db.execute("UPDATE i2_sources SET watermark=?,cursor=NULL,status='idle' WHERE source_key=?",(upper,key))
                db.commit()
                if not result.get('has_more'):break

    def fetch(self,row):
        cached=self.store.work/'queue_cache'/(sha(row['record_key']+row['meta_hash'])+'.json')
        if cached.exists():return json.loads(cached.read_text()),False
        meta=json.loads(row['metadata']);page=meta['page'];source=meta['source_id']
        # Query rows already contain complete scalar metadata. One stable-read guard
        # catches edits during child traversal without downloading historical sources.
        for attempt in range(2):
            tree=self.api.tree(page['id'])
            after=self.api.request('GET','pages/'+page['id'])
            if self.store.metadata_hash(header(after,source))==self.store.metadata_hash(header(page,source)):
                envelope=rest_envelope(after,tree,source)
                classification=self.store.classification(envelope)
                if classification not in ('credential_candidate','excluded'):
                    atomic(cached,canonical(envelope)+'\n')
                return envelope,True
            page=after
        raise RuntimeError('Source kept changing during read; retry later without publishing partial content')

    def process(self,limit=None):
        rows=self.store.db.execute("SELECT * FROM i2_queue WHERE status IN ('pending','fetching','error') ORDER BY record_key").fetchall()
        if limit:rows=rows[:limit]
        # Reuse the pooled transport/global limiter; local writes remain serialized.
        for offset in range(0,len(rows),3):
            batch=rows[offset:offset+3]
            for row in batch:self.store.db.execute("UPDATE i2_queue SET status='fetching',error=NULL WHERE record_key=?",(row['record_key'],))
            self.store.db.commit()
            with ThreadPoolExecutor(max_workers=3) as pool:
                futures=[pool.submit(self.fetch,row) for row in batch]
                for row,future in zip(batch,futures):
                    try:
                        env,fetched=future.result();self.downloaded+=int(fetched);state=self.store.apply(env)
                        self.store.db.execute('UPDATE i2_queue SET status=?,error=NULL WHERE record_key=?',
                                              ('conflict' if state=='conflict' else 'done',row['record_key']))
                    except Exception as exc:
                        self.store.db.execute("UPDATE i2_queue SET status='error',error=? WHERE record_key=?",
                                              (type(exc).__name__,row['record_key']));self.store.counters['fetch_or_apply_errors']+=1
                    self.store.db.commit()


def write_report(store,summary,run_id):
    report_path=store.root/'05-Reports/batch9_incremental_sync.md';report_path.parent.mkdir(parents=True,exist_ok=True)
    records=list(store.db.execute('SELECT title,local_path,status FROM i2_records WHERE applied_version IS NOT NULL ORDER BY title'))
    from .incremental_store import link
    lines=['# 第九批增量同步 · V0.2','',
           '数据采集方式：'+summary['transport']+'。本轮Notion写入：0；历史档案正文下载：0。',
           f"本地已有增量记录：{summary['applied_records']}；唯一正文：{summary['unique_bodies']}；版本：{summary['versions']}。",
           '记录状态：'+json.dumps(summary['records_by_state'],ensure_ascii=False),
           '本次动作：'+json.dumps(summary['changes'],ensure_ascii=False),
           f"开放冲突：{summary['open_conflicts']}；有来源依据的活跃别名：{summary['active_aliases']}；纠错索引：{summary['active_corrections']}。",'',
           '同一正文按哈希只保存一次，来源记录保存独立ID、时间、版本及链接。仅复用既有迁移映射建立本地历史链接，没有复制详细历史全文。',
           '原文中的“本地同步待后续”按云端源版本保留；本地台账已记录实际同步结果，未回写Notion。', '',
           '## 本地入口','',link(store.memory/'INCREMENTAL_START_HERE.md',report_path,'增量记忆总入口'),'',
           '## 来源记录','']
    lines += ['- '+link(store.root/x['local_path'],report_path,x['title'])+' · '+x['status'] for x in records]
    lines += ['','## 本次新增或修改的Markdown','']+[ '- `'+x+'`' for x in summary['changed_markdown_files']]
    lines += ['','历史V0.1工程基线保存在02-Processed/batch9/engineering_baseline_v0.1.tar.gz；原有迁移成果和CLI保留。',
              'REST原生Memories访问诊断见rest_access_diagnostic.json；本轮使用MCP时，不宣称REST权限问题已修复。',
              '没有启用定时任务、后台同步、自动采集、Notion双向写入或跨平台完整历史抓取。']
    atomic(report_path,'\n'.join(lines)+'\n')
    atomic(store.work/('run_'+run_id+'.json'),json.dumps(summary,ensure_ascii=False,indent=2))
    atomic(store.work/'last_sync.json',json.dumps(summary,ensure_ascii=False,indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['apply-mcp','sync-rest','ingest','status'])
    parser.add_argument('root');parser.add_argument('--snapshot');parser.add_argument('--file');parser.add_argument('--source',choices=['chatgpt','claude','codex']);parser.add_argument('--limit',type=int)
    args=parser.parse_args();root=Path(args.root).resolve();config=json.loads((root/'02-Processed/batch9/sync_config.json').read_text())
    (root/'04-Index').mkdir(parents=True,exist_ok=True)
    with (root/'04-Index/incremental_v02.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        store=MemoryStore(root,config);transport=None;run_id=uuid.uuid4().hex
        try:
            if args.command=='status':
                print(json.dumps(store.report('local_status_only'),ensure_ascii=False,indent=2));return
            mode={'apply-mcp':'notion_mcp_snapshot','sync-rest':'notion_rest','ingest':'explicit_manual_jsonl'}[args.command]
            store.db.execute('INSERT INTO i2_runs VALUES (?,?,NULL,?,?,NULL)',(run_id,now(),mode,'running'));store.db.commit()
            if args.command=='apply-mcp':
                if not args.snapshot:parser.error('--snapshot is required')
                bundle=json.loads(Path(args.snapshot).read_text())
                for env in mcp_envelopes(bundle,config['workspace_id'],config['database_id']):store.apply(env)
                key='notion:mcp:'+notion_id(bundle['data_source_id'])
                if bundle.get('complete_listing'):
                    store.db.execute('INSERT OR REPLACE INTO i2_sources VALUES (?,?,NULL,NULL,NULL,?)',
                                     (key,max(x.get('Last edited','') for x in bundle['rows']),'snapshot_applied'));store.db.commit()
            elif args.command=='ingest':
                if not args.file or not args.source:parser.error('--file and --source are required')
                for env in manual_envelopes(args.file,args.source):store.apply(env)
            else:
                secret=os.getenv('NOTION_TOKEN') or os.getenv('NOTION_API_KEY')
                if not secret:
                    proc=subprocess.run(['security','find-generic-password','-s','PAME.Public.Notion','-a','internal-integration','-w'],capture_output=True,text=True,check=True);secret=proc.stdout.strip()
                transport=PooledREST(secret,store.work/'incremental_rest_requests.jsonl',3)
                api=ReadOnlyNotion(transport);collector=RestCollector(store,api)
                collector.discover();collector.process(args.limit)
                store.counters['short_memory_bodies_downloaded']=collector.downloaded
                store.counters['read_only_api_requests']=len(api.calls)
            store.refresh_indexes();summary=store.report(mode)
            store.db.execute('UPDATE i2_runs SET ended_at=?,status=?,summary=? WHERE id=?',
                             (now(),'complete_with_errors' if summary['changes'].get('fetch_or_apply_errors') else ('complete_with_conflicts' if summary['open_conflicts'] else ('partial' if store.db.execute("SELECT count(*) FROM i2_queue WHERE status IN ('pending','fetching','error')").fetchone()[0] else 'complete')),canonical(summary),run_id));store.db.commit()
            write_report(store,summary,run_id)
            print(json.dumps(summary,ensure_ascii=False,indent=2))
        except Exception as exc:
            store.db.execute('UPDATE i2_runs SET ended_at=?,status=?,summary=? WHERE id=?',(now(),'error',canonical({'error_type':type(exc).__name__,'error':str(exc)}),run_id));store.db.commit()
            print(json.dumps({'status':'error','error_type':type(exc).__name__,'error':str(exc),'remote_writes':0},ensure_ascii=False),file=sys.stderr)
            raise SystemExit(2)
        finally:
            if transport:transport.pool.close()
            store.close()


if __name__=='__main__':main()
