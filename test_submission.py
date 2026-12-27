import contextlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from check_submission import VISUAL, validate
from test_ppm import DummySession, HTML, PASS_CHECKS, batch, fake_eval


ROOT = Path(__file__).resolve().parent
HTML_ALT = HTML.replace(b'cx="450"', b'cx="455"')


class SubmissionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(unittest.mock.patch.dict(os.environ))
        for var in ('GITHUB_STEP_SUMMARY', 'GITHUB_OUTPUT', 'GITHUB_EVENT_PATH'):
            os.environ.pop(var, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        self.git('init', '-q')
        self.git('config', 'user.name', 'test')
        self.git('config', 'user.email', 'test@example.invalid')
        Path('submissions').mkdir()
        Path('submissions/.gitkeep').touch()
        self.base = self.commit()
        self.folder = Path('submissions/alice_20261226T110000Z')
        self.m = dict(
            model='test',
            harness='cli',
            effort='high',
            version='1',
            setup='clean',
            duration_ms=1000,
            usage=dict(input=100, cache_read=0, cache_write=0, output=100),
            spec='v1',
        )
        self.pr = dict(
            base=dict(ref='submissions'),
            user=dict(login='Alice'),
            title='Pelican: test / cli / high',
            body=(
                '- Spec: v1\r\n- Version: 1\n- Setup: clean\n- Duration-ms: 1000\n'
                '- Method: single call, start to end\n- Usage: no caching\n' + VISUAL
            ),
        )

    @staticmethod
    def git(*args):
        return subprocess.check_output(['git', *args], text=True).strip()

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-qm', 'test')
        return self.git('rev-parse', 'HEAD')

    def add_bird(self, folder=None, html=HTML, meta=None):
        folder = folder or self.folder
        folder.mkdir()
        (folder / 'metadata.json').write_text(json.dumps(meta or self.m), encoding='utf8')
        (folder / 'pelican.html').write_bytes(html)

    def _patch_eval(self, result=None):
        res = result if result is not None else fake_eval('pass')
        return contextlib.ExitStack()

    def validate_mocked(self, pr, base, head, eval_result=None):
        res = eval_result if eval_result is not None else fake_eval('pass')
        with (
            unittest.mock.patch('ppm.BrowserSession', DummySession),
            unittest.mock.patch('ppm.evaluate_bytes', return_value=res),
        ):
            return validate(pr, base, head)

    def test_success_and_edits(self):
        self.add_bird()
        head = self.commit()
        self.folder.rename('outside')
        self.assertIn('passed', self.validate_mocked(self.pr, self.base, head))
        for changes in [
            dict(base=dict(ref='main')),
            dict(title='wrong'),
            dict(user=dict(login='Bob')),
            dict(body=None),
            *[
                dict(body=self.pr['body'].replace(a, b))
                for a, b in [
                    ('1000', '1001'),
                    ('[x]', '[ ]'),
                    ('no caching', '<usage>'),
                    ('Version: 1', 'Version: 2'),
                    ('Setup: clean', 'Setup: custom'),
                    ('Setup: clean', 'Setup: <metadata.json 中的 setup>'),
                    ('- Setup: clean\n', ''),
                    ('v1', 'v2'),
                    ('Method:', 'Other:'),
                ]
            ],
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.validate_mocked({**self.pr, **changes}, self.base, head)

    def test_eval_status_gating_and_summary(self):
        self.add_bird()
        head = self.commit()
        self.folder.rename('outside')

        # 1. 9/9 pass -> accepted with gallery/ranked summary
        s_pass = Path('summary_pass.md')
        with unittest.mock.patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(s_pass)}):
            self.assertEqual(self.validate_mocked(self.pr, self.base, head, fake_eval('pass')), 'Submission passed')
        self.assertIn('9/9 通过（进入图鉴/榜单）', s_pass.read_text(encoding='utf8'))

        # 2. Safe format-valid motion fail -> accepted into archive, clearly reported
        s_fail = Path('summary_fail.md')
        with unittest.mock.patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(s_fail)}):
            self.assertEqual(
                self.validate_mocked(
                    self.pr, self.base, head, fake_eval('fail', failed={'pedaling': '双脚未跟随脚踏'})
                ),
                'Submission passed',
            )
        fail_text = s_fail.read_text(encoding='utf8')
        self.assertIn('8/9 未通过（仅入实验归档，不进图鉴与榜单）', fail_text)
        self.assertIn('pedaling: 双脚未跟随脚踏', fail_text)

        # 3. preflight_only -> MUST BE REJECTED (never merge without full browser verification!)
        with self.assertRaisesRegex(ValueError, '未完成浏览器运动终审'):
            self.validate_mocked(self.pr, self.base, head, fake_eval('preflight_only'))

        # 4. infra_error -> MUST BE REJECTED
        with self.assertRaisesRegex(ValueError, '基础设施错误'):
            self.validate_mocked(self.pr, self.base, head, fake_eval('infra_error'))

    def test_v2_rejected(self):
        self.add_bird(meta={**self.m, 'spec': 'v2'})
        head = self.commit()
        self.folder.rename('outside')
        pr_v2 = {**self.pr, 'body': self.pr['body'].replace('- Spec: v1', '- Spec: v2')}
        with self.assertRaises(ValueError):
            self.validate_mocked(pr_v2, self.base, head)

    def test_body_ergonomics(self):
        self.add_bird()
        head = self.commit()
        self.folder.rename('outside')
        for method_val, usage_val in [
            ('codex < prompt.txt', 'input < 50k, output < 10k'),
            ('codex < prompt.txt', 'input < 50k; output > 10k'),
        ]:
            body_ok = (
                self.pr['body']
                .replace('single call, start to end', method_val)
                .replace('no caching', usage_val)
            )
            with self.subTest(method_val=method_val, usage_val=usage_val):
                self.assertIn('passed', self.validate_mocked({**self.pr, 'body': body_ok}, self.base, head))
        body_upper = self.pr['body'].replace('- [x]', '- [X]')
        self.assertIn('passed', self.validate_mocked({**self.pr, 'body': body_upper}, self.base, head))
        for bad_body in [
            self.pr['body'].replace('single call, start to end', 'cli <placeholder> run'),
            self.pr['body'].replace('single call, start to end', 'cli < placeholder > run'),
            self.pr['body'].replace('no caching', '<...>'),
            self.pr['body'].replace('no caching', '<…>'),
            self.pr['body'].replace('no caching', '<如何拆分缓存和推理 Token>'),
            self.pr['body'] + '\n' + VISUAL.replace('[x]', '[X]'),
        ]:
            with self.subTest(bad_body=bad_body), self.assertRaises(ValueError):
                self.validate_mocked({**self.pr, 'body': bad_body}, self.base, head)

    def test_draft_cli(self):
        template = Path('.github/pull_request_template.md')
        template.parent.mkdir()
        template.write_bytes((ROOT / template).read_bytes())
        self.add_bird()
        script = str(ROOT / 'check_submission.py')
        env = dict(os.environ, PYTHONUTF8='1', PPM_NO_BROWSER='1')
        draft = subprocess.check_output(
            [sys.executable, script, '--draft', str(self.folder)],
            text=True, encoding='utf8', env=env,
        )
        title, body = draft.split('\n', 1)
        self.assertEqual(title, 'Pelican: test / cli / high')
        self.assertIn('- Spec: v1', body)
        self.assertIn('- Setup: clean', body)

    def test_custom_setup_summary(self):
        template = Path('.github/pull_request_template.md')
        template.parent.mkdir()
        template.write_bytes((ROOT / template).read_bytes())
        base = self.commit()
        self.add_bird(meta={**self.m, 'setup': 'custom'})
        head = self.commit()
        self.folder.rename('outside')
        body = self.pr['body'].replace('- Setup: clean', '- Setup: custom')
        pr_custom = {**self.pr, 'body': body}
        summary = Path('custom_summary.md')
        with unittest.mock.patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(summary)}):
            self.assertIn('passed', self.validate_mocked(pr_custom, base, head, fake_eval('pass')))
        summary_text = summary.read_text(encoding='utf8')
        self.assertIn('9/9 通过（进入默认图鉴，不进正式榜）', summary_text)
        self.assertIn('非纯净环境', summary_text)
        with self.assertRaisesRegex(ValueError, '- Setup: custom'):
            self.validate_mocked({**pr_custom, 'body': self.pr['body']}, base, head)

    def test_invalid_setup_rejected(self):
        self.add_bird(meta={**self.m, 'setup': 'dirty'})
        head = self.commit()
        self.folder.rename('outside')
        pr_dirty = {**self.pr, 'body': self.pr['body'].replace('Setup: clean', 'Setup: dirty')}
        with self.assertRaisesRegex(ValueError, 'setup'):
            self.validate_mocked(pr_dirty, self.base, head)

    def test_validate_from_diverged_main_evaluates_only_new_sample(self):
        self.git('checkout', '-qb', 'submissions')
        self.add_bird(Path('submissions/zed_20261225T120000Z'), html=HTML)
        sub_base = self.commit()
        self.add_bird(html=HTML_ALT)
        pr_ok = self.commit()
        self.git('checkout', '-q', sub_base)
        self.add_bird(html=HTML)
        pr_dup = self.commit()
        self.git('checkout', '-q', self.base)
        Path('README.md').write_text('main diverged\n', encoding='utf8')
        self.commit()

        with (
            unittest.mock.patch('ppm.BrowserSession', DummySession),
            unittest.mock.patch('ppm.evaluate_bytes', return_value=fake_eval('pass')) as mock_eval,
        ):
            self.assertEqual(validate(self.pr, sub_base, pr_ok), 'Submission passed')
        # Only the newly submitted bird is browser-evaluated; historical baseline birds are Layer-A + dedup checked
        self.assertEqual(mock_eval.call_count, 1)
        self.assertEqual(mock_eval.call_args.kwargs['sample_id'], 'alice_20261226T110000Z')

        with self.assertRaisesRegex(ValueError, 'duplicate HTML'):
            self.validate_mocked(self.pr, sub_base, pr_dup)

    def test_repo_pr_and_complete_deletions(self):
        Path('README.md').touch()
        head = self.commit()
        self.assertEqual(validate(dict(title='docs', base=dict(ref='main')), self.base, head), 'Repository PR')
        with self.assertRaises(ValueError):
            validate(self.pr, self.base, head)

        self.add_bird()
        base = self.commit()
        (self.folder / 'metadata.json').unlink()
        (self.folder / 'pelican.html').unlink()
        self.folder.rmdir()
        Path('README.md').write_text('removed invalid entry\n', encoding='utf8')
        head = self.commit()
        self.assertEqual(
            validate(dict(title='Remove invalid submission', base=dict(ref='main')), base, head),
            'Repository PR',
        )
        with self.assertRaises(ValueError):
            validate(dict(title='Pelican: test / cli / high', base=dict(ref='main')), base, head)
        with self.assertRaises(ValueError):
            validate(dict(self.pr, title='Remove invalid submission'), base, head)
        self.git('checkout', '-q', base)
        (self.folder / 'pelican.html').unlink()
        with self.assertRaises(ValueError):
            validate(dict(title='Partial delete', base=dict(ref='main')), base, self.commit())
        self.git('checkout', '-q', base)
        Path('submissions/.gitkeep').unlink()
        with self.assertRaises(ValueError):
            validate(dict(title='Delete gitkeep', base=dict(ref='main')), base, self.commit())

    def test_mixed_two_birds_old_entry_symlink_duplicate(self):
        self.add_bird()
        Path('ppm.py').touch()
        with self.assertRaises(ValueError):
            self.validate_mocked(dict(self.pr, title='docs'), self.base, self.commit())

        self.git('checkout', '-q', self.base)
        self.add_bird()
        self.add_bird(Path('submissions/alice_20261226T120000Z'))
        with self.assertRaises(ValueError):
            self.validate_mocked(self.pr, self.base, self.commit())

        self.git('checkout', '-q', self.base)
        self.add_bird()
        base = self.commit()
        (self.folder / 'metadata.json').write_text('{}', encoding='utf8')
        (self.folder / 'pelican.html').unlink()
        with self.assertRaisesRegex(ValueError, '历史'):
            self.validate_mocked(self.pr, base, self.commit())

        self.git('checkout', '-q', self.base)
        self.add_bird()
        rel = f'{self.folder.as_posix()}/pelican.html'
        (self.folder / 'pelican.html').unlink()
        self.git('add', '-A')
        oid = subprocess.check_output(['git', 'hash-object', '-w', '--stdin'], input=b'metadata.json').decode().strip()
        self.git('update-index', '--add', '--cacheinfo', f'120000,{oid},{rel}')
        self.git('commit', '-qm', 'symlink')
        with self.assertRaisesRegex(ValueError, '普通'):
            self.validate_mocked(self.pr, self.base, self.git('rev-parse', 'HEAD'))

        self.git('checkout', '-q', self.base)
        self.add_bird(Path('submissions/zed_20261225T120000Z'))
        dup_base = self.commit()
        self.add_bird()
        dup_head = self.commit()
        self.folder.rename('outside')
        with self.assertRaisesRegex(ValueError, 'duplicate HTML'):
            self.validate_mocked(self.pr, dup_base, dup_head)
