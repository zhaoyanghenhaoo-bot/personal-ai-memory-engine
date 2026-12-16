"""Offline Notion packing and link planning. Never writes to Notion or formal memory."""
import collections, hashlib, json, os, re, sqlite3
from pathlib import Path
from urllib.parse import unquote
from . import cli
from .image_policy import active, require_export_context

VERSION='notion-plan-v1'
LINK=re.compile(r'\[([^\]]*)\]\((?:<([^>]+)>|([^\s)]+))(?:\s+"[^"]*")?\)')
def digest(x):return hashlib.sha256(x.encode('utf-8')).hexdigest()
def split_exact(text, size=12000):return [text[i:i+size] for i in range(0,len(text),size)] or ['']
def jsonwrite(path,obj):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);raw=json.dumps(obj,ensure_ascii=False,indent=2)+'\n'
 if not path.exists() or path.read_text()!=raw:path.write_text(raw)
def link_target(source,target):
 if re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:',target) and not target.startswith('file:'):return None
 return str((Path(source).parent/unquote(target.split('#')[0])).resolve())

