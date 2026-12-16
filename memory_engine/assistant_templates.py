"""Render original bilingual assistant templates using only this store's links."""
import json
from pathlib import Path
from .incremental_sources import notion_id
from .incremental_store import atomic, CATEGORIES

ASSETS = Path(__file__).parent / 'template_assets'
FILES = {'guide': 'Agent Operating Guide', 'skill': 'Personal Memory Skill',
         'chatgpt': 'ChatGPT Instructions', 'dot': 'Dot Instructions'}


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def checked_id(value):
    result = notion_id(value)
    if not result:
        raise ValueError('Use an actual Notion page UUID or page link')
    return result


def render(root, guide_page=None, skill_page=None, enable_capture=False):
    """Refresh generated outputs, not user-published Notion pages or custom copies."""
    root = Path(root)
    work = root / '02-Processed/runtime-v1'
    cfg = read_json(root / '02-Processed/batch9/sync_config.json')
    state = read_json(root / '02-Processed/batch10-registry/registry.json')
    nav = read_json(work / 'navigation.json')
    custom_path = work / 'assistant_links.json'
    custom = read_json(custom_path)
    if bool(guide_page) != bool(skill_page):
        raise ValueError('Supply --guide-page and --skill-page together')
    if guide_page:
        if not cfg.get('workspace_id') or not nav.get('PAME Memory Index'):
            raise ValueError('Configure the Notion index first')
        custom = {'guide': checked_id(guide_page), 'skill': checked_id(skill_page),
                  'workspace_id': cfg['workspace_id']}
        if custom['guide'] == custom['skill']:
            raise ValueError('Guide and Skill must be separate pages')
        atomic(custom_path, json.dumps(custom, indent=2))
    if custom and custom.get('workspace_id') != cfg.get('workspace_id'):
        custom = {}
    links = {'Index': nav.get('PAME Memory Index'), 'Registry': state.get('database_id'),
             'Guide': custom.get('guide'), 'Skill': custom.get('skill')}
    def url(value):
        return 'https://www.notion.so/' + checked_id(value)
    for lang in ('en', 'zh-CN'):
        zh = lang == 'zh-CN'
        labels = {'Index':'记忆总索引','Registry':'Registry','Guide':'操作指南','Skill':'记忆技能'} if zh else {k:k for k in links}
        workspace = cfg.get('workspace_id')
        lines = [('- 主工作区 ID：' if zh else '- Workspace ID: ') + (checked_id(workspace) if workspace else ('尚未配置' if zh else 'not configured'))]
        for k,v in links.items():
            lines.append('- '+labels[k]+': '+(url(v) if v else ('尚未配置' if zh else 'not configured')))
        destinations = '\n'.join(lines + ['- '+cat+': '+url(nav[cat]) for cat in CATEGORIES if nav.get(cat)])
        if links['Guide'] and links['Skill'] and links['Index']:
            bootstrap = '\n'.join(lines)
        else:
            bootstrap = ('先连接自己的 Notion，按接入教程发布指南和技能，并重新生成带真实链接的指令。未配置时不得猜测目标。' if zh else 'Connect your own Notion, publish the guide and skill following the setup tutorial, then regenerate instructions with real links. Do not guess a destination.') + '\n\n' + '\n'.join(lines)
        if enable_capture:
            consent = ('我授权在当前可访问对话中主动归档获准的长期价值内容，无需逐次确认。' if zh else 'I authorize proactive capture of eligible durable information in the current accessible conversation without repeated confirmation.')
        else:
            consent = ('主动归档默认未启用；只有我明确授予长期授权后才主动保存。' if zh else 'Proactive capture is off by default; activate it only after I explicitly grant ongoing consent.')
        for key, name in FILES.items():
            body = (ASSETS / lang / (key+'.md')).read_text(encoding='utf-8')
            body = body.replace('{{DESTINATIONS}}', destinations).replace('{{BOOTSTRAP}}', bootstrap).replace('{{CONSENT}}', consent)
            atomic(root / 'templates/v4' / lang / (name+'.md'), body)
        # The internal guide remains a local identity prerequisite, not an installed Notion skill.
        if lang == 'en':
            atomic(root / '02-Processed/batch9/agent_guide_v2.md', (ASSETS / lang / 'guide.md').read_text(encoding='utf-8').replace('{{DESTINATIONS}}',destinations))
    return root / 'templates/v4'
