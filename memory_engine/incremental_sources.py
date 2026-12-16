"""Read-only source adapters. No implicit chat history collection or remote writes."""
import copy
import html
from html.parser import HTMLParser
import json
import re
import time
from urllib.parse import urlsplit

from .notion_migrate import UncertainWrite

UUID = re.compile(r'[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}')


def notion_id(value):
    found = UUID.findall(str(value))
    return found[0].replace('-', '').lower() if found else None


def title_of(page):
    return ''.join(x.get('plain_text', x.get('text', {}).get('content', ''))
                   for p in page.get('properties', {}).values() if p.get('type') == 'title'
                   for x in p.get('title', []))


def type_of(page):
    p = page.get('properties', {}).get('Type', {})
    return (p.get('select') or {}).get('name', 'Unknown')


class ReadOnlyNotion:
    def __init__(self, transport):
        self.transport = transport
        self.calls = []

    def request(self, method, path, data=None):
        query = method == 'POST' and re.fullmatch(r'data_sources/[0-9a-fA-F-]+/query', path)
        if method != 'GET' and not query:
            raise PermissionError('Incremental source adapter forbids remote mutations')
        self.calls.append({'method': method, 'endpoint': path.split('/')[0], 'read_only': True})
        for attempt in range(3):
            try:
                return self.transport.request(method, path, data)
            except UncertainWrite:
                if not query or attempt == 2: raise
                time.sleep(2 ** attempt)  # A database query is an idempotent read.

    def children(self, parent):
        result = []; cursor = None; seen = set()
        while True:
            path = 'blocks/' + parent + '/children?page_size=100'
            if cursor: path += '&start_cursor=' + cursor
            page = self.request('GET', path); result.extend(page['results'])
            if not page.get('has_more'): return result
            cursor = page.get('next_cursor')
            if not cursor or cursor in seen: raise ValueError('Invalid pagination cursor')
            seen.add(cursor)

    def tree(self, parent, seen=None):
        seen = set() if seen is None else seen
        if parent in seen: raise ValueError('Cyclic block tree')
        seen.add(parent); result = self.children(parent)
        for block in result:
            kind = block['type']
            # References stay references: do not expand another page, database, or synced source.
            if block.get('has_children') and kind not in ('child_page', 'child_database'):
                if kind == 'synced_block' and block[kind].get('synced_from'):
                    block['_unsupported_reference'] = True
                else: block['_children'] = self.tree(block['id'], seen)
        return result


def rich_text(parts):
    text = []; markdown = []; links = []
    for part in parts:
        value = part.get('plain_text', part.get('text', {}).get('content', ''))
        url = (part.get('text', {}).get('link') or {}).get('url') or part.get('href')
        mention = part.get('mention', {})
        if mention.get('type') == 'page': url = 'https://www.notion.so/' + mention['page']['id'].replace('-', '')
        if mention.get('type') == 'database': url = 'https://www.notion.so/' + mention['database']['id'].replace('-', '')
        if mention.get('type') == 'date' and not value:
            value = mention['date']['start'] + (' — '+mention['date']['end'] if mention['date'].get('end') else '')
        text.append(value)
        if url:
            links.append({'url': url, 'label': value}); markdown.append('['+value.replace(']', '\\]')+'](<'+url+'>)')
        else: markdown.append(value)
    return ''.join(text), ''.join(markdown), links


def render_blocks(blocks):
    plain = []; md = []; links = []; unsupported = []
    for block in blocks:
        kind = block['type']; data = block.get(kind, {})
        if kind in ('paragraph','heading_1','heading_2','heading_3','bulleted_list_item','numbered_list_item','quote','callout','toggle','to_do','code'):
            text, rendered, refs = rich_text(data.get('rich_text', [])); plain.append(text); links.extend(refs)
            prefix = {'heading_1':'# ','heading_2':'## ','heading_3':'### ','bulleted_list_item':'- ','numbered_list_item':'1. ','quote':'> '}.get(kind, '')
            if kind == 'code': rendered = '```'+data.get('language', '')+'\n'+rendered+'\n```'
            md.append(prefix+rendered)
        elif kind == 'divider': md.append('---'); plain.append('')
        elif kind == 'table_row':
            cells = [rich_text(x) for x in data.get('cells', [])]
            plain.append('\t'.join(x[0] for x in cells)); md.append('| '+' | '.join(x[1] for x in cells)+' |')
            for cell in cells: links.extend(cell[2])
        elif kind in ('bookmark','link_preview'):
            url=data.get('url',''); plain.append(url);md.append('<'+url+'>');links.append({'url':url,'label':url})
        elif kind == 'link_to_page':
            ident=data.get('page_id') or data.get('database_id');url='https://www.notion.so/'+ident.replace('-','') if ident else ''
            plain.append(url);md.append('<'+url+'>');links.append({'url':url,'label':'来源页面'})
        elif kind not in ('table','column_list','column','synced_block'):
            unsupported.append(kind)
        if block.get('_unsupported_reference'): unsupported.append('external_synced_block')
        if block.get('_children'):
            child = render_blocks(block['_children']);plain.append(child['text']);md.append(child['markdown']);links.extend(child['links']);unsupported.extend(child['unsupported'])
    return {'text':'\n\n'.join(plain),'markdown':'\n\n'.join(md),'links':links,'unsupported':sorted(set(unsupported))}


def rest_envelope(page, tree, source_id):
    body = render_blocks(tree)
    return {'provider':'notion','external_id':notion_id(page['id']), 'source_id':notion_id(source_id),
            'title':title_of(page), 'memory_type':type_of(page), 'created_time':page.get('created_time'),
            'last_edited_time':page.get('last_edited_time'), 'url':page.get('url') or 'https://www.notion.so/'+notion_id(page['id']),
            'properties':page.get('properties',{}), 'transport':'notion_rest',
            'body':body, 'raw_snapshot':{'page':page,'blocks':tree},
            'archived':page.get('archived',False) or page.get('in_trash',False)}


class Markup(HTMLParser):
    """Decode the bounded MCP page-content markup, preserving its source snapshot."""
    def __init__(self):
        super().__init__(convert_charrefs=True);self.text=[];self.md=[];self.links=[];self.mention=None
    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs)
        if tag=='mention':self.mention={'url':attrs.get('url',''),'label':''}
        elif tag=='br':self.text.append('\n');self.md.append('\n')
        elif tag=='date':
            value=attrs.get('start','')+(' — '+attrs['end'] if attrs.get('end') else '')
            self.text.append(value);self.md.append(value)
    def handle_endtag(self, tag):
        if tag=='mention' and self.mention:
            x=self.mention;self.links.append(x);self.md.append('['+x['label']+'](<'+x['url']+'>)');self.mention=None
    def handle_data(self, data):
        self.text.append(data)
        if self.mention:self.mention['label']+=data
        else:self.md.append(data)


def mcp_envelopes(bundle, workspace_id, database_id):
    if notion_id(bundle['workspace_id'])!=notion_id(workspace_id) or notion_id(bundle['database_id'])!=notion_id(database_id):
        raise ValueError('MCP snapshot workspace/database mismatch')
    if not bundle.get('read_only_remote'):raise ValueError('Untrusted snapshot manifest')
    if not bundle.get('complete_listing'):
        requested={notion_id(x) for x in bundle.get('explicit_page_ids',[])}
        actual={notion_id(x['url']) for x in bundle.get('rows',[])}
        fetched={notion_id(x['id']) for x in bundle.get('pages',[])}
        if not requested or None in requested or actual!=requested or fetched!=requested:raise ValueError('Partial snapshot needs exact explicit page scope')
    dates={notion_id(x['url']):x for x in bundle.get('creation_metadata',[])}
    pages={notion_id(x['id']):x for x in bundle['pages']}
    for row in bundle['rows']:
        ident=notion_id(row['url']); page=pages.get(ident);created=dates.get(ident,{}).get('createdTime')
        record={'provider':'notion','external_id':ident,'source_id':notion_id(bundle['data_source_id']),
                'title':row['Title'],'memory_type':row.get('Type','Unknown'),'created_time':created,
                'last_edited_time':row.get('Last edited'), 'url':row['url'], 'properties':copy.deepcopy(row),
                'transport':'notion_mcp_snapshot','metadata_precision':{'created':'source SQL seconds','edited':'source row value'},
                'raw_snapshot':{'row':row,'created_metadata':dates.get(ident),'page':page}}
        if page:
            match=re.search(r'<content>\n?(.*?)\n?</content>',page['text'],re.S)
            if not match:raise ValueError('MCP page content missing')
            parser=Markup();parser.feed(match.group(1));parser.close()
            record['body']={'text':''.join(parser.text),'markdown':''.join(parser.md),'links':parser.links,'unsupported':[]}
        else:record['body']=None  # Fixture rows may be isolated without fetching their body.
        yield record


def manual_envelopes(path, provider):
    if provider not in ('chatgpt','claude','codex'):raise ValueError('Only explicit manual source adapters are available')
    with open(path) as stream:
        for line in stream:
            if not line.strip():continue
            obj=json.loads(line)
            if not obj.get('external_id') or not isinstance(obj.get('text'),str):raise ValueError('Stable external_id and text are required')
            yield {'provider':provider,'external_id':str(obj['external_id']),'source_id':'manual',
                   'title':obj.get('title',obj['external_id']),'memory_type':obj.get('memory_type','Notes'),
                   'created_time':obj.get('created_time'),'last_edited_time':obj.get('last_edited_time'),
                   'url':obj.get('source_url'),'transport':'explicit_manual_jsonl','properties':obj.get('metadata',{}),
                   'excluded_image_derived':obj.get('excluded_image_derived',False),'policy_status':obj.get('policy_status'),'role':obj.get('role','unknown'),'content_type':obj.get('content_type','visible'),
                   'body':{'text':obj['text'],'markdown':obj['text'],'links':obj.get('links',[]),'unsupported':[]},
                   'aliases':obj.get('aliases',[]),'corrections':obj.get('corrections',[]),'raw_snapshot':obj}
