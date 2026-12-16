import json
import tempfile
import unittest
from pathlib import Path
from memory_engine.public import setup
from memory_engine.assistant_templates import render

class AssistantTemplateTests(unittest.TestCase):
    def test_fresh_store_and_explicit_consent(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)/'store'
            setup(root)
            out = root/'templates/v4'
            self.assertEqual(len(list(out.glob('*/*.md'))), 8)
            for file in out.glob('*/*.md'):
                body = file.read_text(encoding='utf-8')
                self.assertIn('V4.0', body)
                self.assertNotIn('{{', body)
            self.assertIn('off by default', (out/'en/ChatGPT Instructions.md').read_text())
            self.assertIn('默认未启用', (out/'zh-CN/Dot Instructions.md').read_text())
            render(root, enable_capture=True)
            self.assertIn('I authorize proactive capture', (out/'en/Dot Instructions.md').read_text())
            self.assertIn('我授权', (out/'zh-CN/ChatGPT Instructions.md').read_text())
            events=json.loads((root/'02-Processed/runtime-v1/events.json').read_text())
            self.assertFalse(events['enabled'])
            self.assertEqual(events['allowed_thread_ids'], [])

    def test_connected_links_and_refresh(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)/'store'
            setup(root)
            def put(rel, value):
                path=root/rel;path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps(value), encoding='utf-8')
            wid='11111111-1111-1111-1111-111111111111'
            index='22222222-2222-2222-2222-222222222222'
            registry='33333333-3333-3333-3333-333333333333'
            guide='44444444-4444-4444-4444-444444444444'
            skill='55555555-5555-5555-5555-555555555555'
            put('02-Processed/batch9/sync_config.json', {'workspace_id':wid,'root_page_id':index})
            put('02-Processed/batch10-registry/registry.json', {'database_id':registry})
            put('02-Processed/runtime-v1/navigation.json', {'PAME Memory Index':index})
            out=render(root,guide,skill,True)
            self.assertIn(guide.replace('-',''),(out/'en/ChatGPT Instructions.md').read_text())
            self.assertIn(skill.replace('-',''),(out/'zh-CN/Dot Instructions.md').read_text())
            render(root)
            self.assertIn(index.replace('-',''),(out/'en/Dot Instructions.md').read_text())
            self.assertIn('off by default',(out/'en/Dot Instructions.md').read_text())
            with self.assertRaises(ValueError):render(root,guide)
            with self.assertRaises(ValueError):render(root,guide,guide)
            with self.assertRaises(ValueError):render(root,'invalid',skill)
