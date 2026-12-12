import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

import preflight


class PreflightTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_webpage_requires_three_readable_jpegs(self):
        task = self.root / 'webpage' / 'demo'
        (task / 'prototypes').mkdir(parents=True)
        (task / 'workflow.json').write_text('[]')
        for name in ('desktop', 'tablet'):
            (task / f'prototypes/{name}.jpg').write_bytes(b'\xff\xd8\xff\xe0fixture\xff\xd9')
        with self.assertRaisesRegex(ValueError, 'mobile.jpg'):
            preflight.validate_webpage(self.root, ['demo'])
        mobile = task / 'prototypes/mobile.jpg'
        mobile.write_bytes(b'\xff\xd8\xff\xe0fixture\xff\xd9')
        self.assertEqual(preflight.validate_webpage(self.root, ['demo'])['prototype_count'], 3)
        mobile.write_bytes(b'')
        with self.assertRaisesRegex(ValueError, 'mobile.jpg'):
            preflight.validate_webpage(self.root, ['demo'])

    def test_truncated_model_shard_detected_without_scanning_tensor_payload(self):
        index = {'w': 'model-00001-of-00001.safetensors'}
        shard = self.root / index['w']
        header = json.dumps({'w': {'dtype': 'U8', 'shape': [3], 'data_offsets': [0, 3]}}).encode()
        shard.write_bytes(len(header).to_bytes(8, 'little') + header + b'xy')
        with self.assertRaisesRegex(ValueError, 'truncated|size'):
            preflight.check_shards(self.root, index)
        with shard.open('ab') as stream:
            stream.write(b'z')
        self.assertEqual(preflight.check_shards(self.root, index), 1)

    def test_incomplete_numbered_shard_set_is_reported(self):
        with self.assertRaisesRegex(ValueError, 'incomplete|Incomplete'):
            preflight.check_shards(self.root, {'w': 'model-00001-of-00002.safetensors'})

    @unittest.skipUnless(importlib.util.find_spec('jsonschema'), 'Run with jsonschema in benchmark Python')
    def test_h_validates_contract_schema_and_referenced_hook_script(self):
        cap = self.root / 'capabilities/example'
        cap.mkdir(parents=True)
        (self.root / 'orchestrator.md').write_text('Use skills')
        (cap / 'SKILL.md').write_text('Check inputs')
        contract = {'id': 'example', 'description': 'Example', 'scope': ['page'], 'dependencies': [],
                    'interfaces': [], 'runtime_requirements': {'packages': [], 'commands': []}}
        (cap / 'contract.json').write_text(json.dumps(contract))
        self.assertEqual(preflight.validate_h(self.root)['capabilities'], ['example'])
        (cap / 'contract.json').write_text(json.dumps({**contract, 'unexpected': True}))
        with self.assertRaisesRegex(ValueError, 'contract.json'):
            preflight.validate_h(self.root)
        (cap / 'contract.json').write_text(json.dumps(contract))
        (self.root / 'hooks').mkdir()
        hook = {'type': 'command', 'command': 'python /workspace/.claude/hooks/missing.py', 'timeout': 5}
        (self.root / 'settings.json').write_text(json.dumps({'hooks': {'Stop': [{'hooks': [hook]}]}}))
        with self.assertRaisesRegex(ValueError, 'missing.py'):
            preflight.validate_h(self.root)

    @unittest.skipUnless(importlib.util.find_spec('jsonschema'), 'Run with jsonschema in benchmark Python')
    def test_every_formal_harness_validates(self):
        for name in ('H0', 'H1', 'H2', 'H3', 'H4'):
            with self.subTest(name=name):
                harness = preflight.ROOT / 'harnesses' / name
                self.assertEqual(set(p.name for p in harness.iterdir()),
                                 {'orchestrator.md', 'capabilities', 'settings.json', 'hooks'})
                self.assertEqual(list((harness / 'hooks').iterdir()), [harness / 'hooks/delivery.py'])
                self.assertTrue(preflight.validate_h(harness)['capabilities'])

    def test_unmounted_or_writable_h_cannot_pass_live_probe(self):
        expected = {'h_files': {'/workspace/CLAUDE.md': 'abc'}, 'h_mounts': {'/workspace/CLAUDE.md': 'ro'}}
        with self.assertRaisesRegex(RuntimeError, 'h_mounts'):
            preflight.compare_probe(expected, {**expected, 'h_mounts': {'/workspace/CLAUDE.md': 'rw'}})
        with self.assertRaisesRegex(RuntimeError, 'actor_clock'):
            preflight.compare_probe({'actor_clock': False}, {'actor_clock': True})

    def test_entrypoint_and_symlinks_must_stay_inside_mounted_directory(self):
        skills = self.root / 'capabilities'
        skills.mkdir()
        (self.root / 'offmount.py').write_text('x=1')
        (skills / 'bad.py').symlink_to('../offmount.py')
        with self.assertRaisesRegex(ValueError, 'inside'):
            preflight.contained(skills / 'bad.py', skills)
        with self.assertRaisesRegex(ValueError, 'missing|No such'):
            preflight.contained(skills / 'missing.py', skills)

    def test_searches_nested_control_paths_for_clock_and_runtime_instructions(self):
        nested = self.root / 'a/b'
        nested.mkdir(parents=True)
        (nested / 'Actor-Clock.tmp').touch()
        (nested / 'runtime-claude-extra.md').touch()
        (nested / 'legitimate.txt').touch()
        self.assertEqual(preflight.clock_paths(self.root), ['a/b/Actor-Clock.tmp', 'a/b/runtime-claude-extra.md'])

    def test_python_syntax_is_checked_without_creating_cache(self):
        script = self.root / 'bad.py'
        script.write_text('def oops(:')
        with self.assertRaisesRegex(ValueError, 'bad.py'):
            preflight.check_script(script)
        self.assertFalse((self.root / '__pycache__').exists())


if __name__ == '__main__':
    unittest.main()
