"""Exercise the same project selection and workspace copy used by the Level 1 worker."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "actor/local_qwen38/portable_l1"))
sys.path.insert(0, str(ROOT / "actor"))


class WebpageInputs(unittest.TestCase):
    def test_selected_project_keeps_hidden_evaluator_files_outside_workspace(self):
        from common import webpage_projects
        from vision2web.core.config import Config
        from vision2web.inference.engine import InferenceEngine
        from vision2web.inference.prompts import WEBPAGE_PROMPT, get_prompt_for_task

        with tempfile.TemporaryDirectory() as root:
            dataset = Path(root) / 'datasets'
            task = dataset / 'webpage' / 'demo'
            for path, content in {'prototypes/desktop.jpg': 'image', 'prototypes/tablet.jpg': 'image',
                                  'prototypes/mobile.jpg': 'image', 'resources/logo.svg': 'logo',
                                  'prompt.txt': 'unused', 'workflow.json': 'hidden',
                                  'prd.md': 'unused'}.items():
                file = task / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(content)
            project, = webpage_projects(dataset, ['demo'])
            self.assertEqual(get_prompt_for_task(project.task_type), WEBPAGE_PROMPT)
            cfg = Config()
            cfg.results_dir = Path(root) / 'output'
            cfg.inference.model = 'fixture'
            cfg.inference.api_key = 'local-fixture'
            engine = InferenceEngine(cfg)
            workspace = engine._get_project_workspace(project)
            engine._copy_project_files(project, workspace)
            self.assertEqual(workspace, cfg.results_dir / 'webpage/claude_code/fixture/demo')
            self.assertEqual({p.relative_to(workspace).as_posix() for p in workspace.rglob('*') if p.is_file()},
                             {'prototypes/desktop.jpg', 'prototypes/tablet.jpg', 'prototypes/mobile.jpg',
                              'resources/logo.svg'})
            (task / 'prototypes/mobile.jpg').unlink()
            with self.assertRaisesRegex(ValueError, 'mobile.jpg'):
                webpage_projects(dataset, ['demo'])


if __name__ == '__main__':
    unittest.main()
