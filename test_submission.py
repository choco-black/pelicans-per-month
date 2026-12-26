import contextlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from check_submission import validate, VISUAL
from test_ppm import HTML, batch


ROOT = Path(__file__).resolve().parent
HTML_ALT = HTML.replace(b'M0 0', b'M1 1')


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
        self.m = batch()[0]
        del self.m['author'], self.m['sample']
        self.m.update(version='1', spec='v1')
        self.pr = dict(base=dict(ref='submissions'), user=dict(login='Alice'), title='Pelican: test / cli / high',
                       body='- Spec: v1\r\n- Version: 1\n- Setup: clean\n- Duration-ms: 1000\n'
                            '- Method: single call, start to end\n- Usage: no caching\n' + VISUAL)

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

    def test_success_and_edits(self):
        self.add_bird()
        head = self.commit()
        self.folder.rename('outside')
        self.assertIn('passed', validate(self.pr, self.base, head))
        for changes in [dict(base=dict(ref='main')), dict(title='wrong'), dict(user=dict(login='Bob')), dict(body=None),
                        *[dict(body=self.pr['body'].replace(a, b)) for a, b in
                          [('1000', '1001'), ('[x]', '[ ]'), ('no caching', '<usage>'),
                           ('Version: 1', 'Version: 2'), ('Setup: clean', 'Setup: custom'),
                           ('Setup: clean', 'Setup: <metadata.json 中的 setup>'),
                           ('- Setup: clean\n', ''), ('v1', 'v2'), ('Method:', 'Other:')]]]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate({**self.pr, **changes}, self.base, head)

    def test_v2_rejected(self):
        self.add_bird(meta={**self.m, 'spec': 'v2'})
        head = self.commit()
        self.folder.rename('outside')
        pr_v2 = {**self.pr, 'body': self.pr['body'].replace('- Spec: v1', '- Spec: v2')}
        with self.assertRaises(ValueError):
            validate(pr_v2, self.base, head)

    def test_body_ergonomics(self):
        self.add_bird()
        head = self.commit()
        self.folder.rename('outside')
        # Bare '<' like shell redirection or inequality must be accepted.
        for method_val, usage_val in [
            ('codex < prompt.txt', 'input < 50k, output < 10k'),
            ('codex < prompt.txt', 'input < 50k; output > 10k'),
        ]:
            body_ok = (self.pr['body']
                       .replace('single call, start to end', method_val)
                       .replace('no caching', usage_val))
            with self.subTest(method_val=method_val, usage_val=usage_val):
                self.assertIn('passed', validate({**self.pr, 'body': body_ok}, self.base, head))
        # Uppercase [X] checkbox must be accepted.
        body_upper = self.pr['body'].replace('- [x]', '- [X]')
        self.assertIn('passed', validate({**self.pr, 'body': body_upper}, self.base, head))
        # Unreplaced placeholders and duplicate checkboxes must be rejected.
        for bad_body in [
            self.pr['body'].replace('single call, start to end', 'cli <placeholder> run'),
            self.pr['body'].replace('single call, start to end', 'cli < placeholder > run'),
            self.pr['body'].replace('no caching', '<...>'),
            self.pr['body'].replace('no caching', '<…>'),
            self.pr['body'].replace('no caching', '<如何拆分缓存和推理 Token>'),
            self.pr['body'] + '\n' + VISUAL.replace('[x]', '[X]'),
        ]:
            with self.subTest(bad_body=bad_body), self.assertRaises(ValueError):
                validate({**self.pr, 'body': bad_body}, self.base, head)

    def test_draft_and_event(self):
        template = Path('.github/pull_request_template.md')
        template.parent.mkdir()
        template.write_bytes((ROOT / template).read_bytes())
        base = self.commit()
        self.add_bird()
        script = str(ROOT / 'check_submission.py')
        env = dict(os.environ, PYTHONUTF8='1')
        draft = subprocess.check_output([sys.executable, script, '--draft', str(self.folder)],
                                        text=True, encoding='utf8', env=env)
        title, body = draft.split('\n', 1)
        self.assertIn('- Spec: v1', body)
        self.assertIn('- Setup: clean', body)
        body = body.replace('<实际客户端调用方式和计时起止点>', 'CLI start to finish')
        body = body.replace('<如何拆分缓存和推理 Token>', 'zero cache').replace('[ ]', '[x]')
        head = self.commit()
        self.git('checkout', '-q', base)
        self.git('fetch', '-q', '.', head)
        event = dict(self.pr, title=title, body=body, base=dict(sha=base, ref='submissions'), head=dict(sha=head))
        Path('event.json').write_text(json.dumps(dict(pull_request=event)), encoding='utf8')
        result = subprocess.check_output(
            [sys.executable, script], text=True, encoding='utf8',
            env=dict(env, GITHUB_EVENT_PATH='event.json', GITHUB_OUTPUT='result', GITHUB_STEP_SUMMARY='summary.md'),
        )
        self.assertIn('passed', result)
        self.assertEqual(Path('result').read_text(encoding='utf8'), 'eligible=yes\n')
        self.assertTrue(Path('summary.md').read_text(encoding='utf8').startswith('### v1 · clean · '))

    def test_custom_setup_draft_and_validation(self):
        template = Path('.github/pull_request_template.md')
        template.parent.mkdir()
        template.write_bytes((ROOT / template).read_bytes())
        base = self.commit()
        self.add_bird(meta={**self.m, 'setup': 'custom'})
        script = str(ROOT / 'check_submission.py')
        env = dict(os.environ, PYTHONUTF8='1')
        draft = subprocess.check_output([sys.executable, script, '--draft', str(self.folder)],
                                        text=True, encoding='utf8', env=env)
        title, body = draft.split('\n', 1)
        self.assertIn('- Setup: custom', body)
        body = body.replace('<实际客户端调用方式和计时起止点>', 'GUI interactive run')
        body = body.replace('<如何拆分缓存和推理 Token>', 'zero cache').replace('[ ]', '[x]')
        head = self.commit()
        self.folder.rename('outside')
        pr_custom = {**self.pr, 'title': title, 'body': body}
        summary = Path('custom_summary.md')
        with unittest.mock.patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(summary)}):
            self.assertIn('passed', validate(pr_custom, base, head))
        summary_text = summary.read_text(encoding='utf8')
        self.assertTrue(summary_text.startswith('### v1 · custom · '))
        self.assertIn('非纯净环境', summary_text)
        # Mismatched Setup: clean in PR body must fail for a custom submission
        with self.assertRaisesRegex(ValueError, '- Setup: custom'):
            validate({**pr_custom, 'body': body.replace('- Setup: custom', '- Setup: clean')}, base, head)

    def test_invalid_setup_rejected(self):
        self.add_bird(meta={**self.m, 'setup': 'dirty'})
        head = self.commit()
        self.folder.rename('outside')
        pr_dirty = {**self.pr, 'body': self.pr['body'].replace('Setup: clean', 'Setup: dirty')}
        with self.assertRaisesRegex(ValueError, 'setup'):
            validate(pr_dirty, self.base, head)

    def test_validate_from_diverged_main(self):
        # Simulate submissions advancing ahead of main, while CI checks out main.
        self.git('checkout', '-qb', 'submissions')
        self.add_bird(Path('submissions/zed_20261225T120000Z'), html=HTML)
        sub_base = self.commit()
        # Valid PR against submissions (different HTML from zed).
        self.add_bird(html=HTML_ALT)
        pr_ok = self.commit()
        # Duplicate PR against submissions (same HTML as zed, which is NOT on main).
        self.git('checkout', '-q', sub_base)
        self.add_bird(html=HTML)
        pr_dup = self.commit()
        # Diverge main so HEAD != sub_base and working dir lacks zed.
        self.git('checkout', '-q', self.base)
        Path('README.md').write_text('main diverged\n', encoding='utf8')
        main_head = self.commit()
        self.assertNotEqual(main_head, sub_base)
        self.assertFalse(Path('submissions/zed_20261225T120000Z').exists())
        # CLI run from main checkout validates PR targeting submissions.
        script = str(ROOT / 'check_submission.py')
        env = dict(os.environ, PYTHONUTF8='1')
        self.git('fetch', '-q', '.', pr_ok)
        event = dict(self.pr, base=dict(sha=sub_base, ref='submissions'), head=dict(sha=pr_ok))
        Path('event.json').write_text(json.dumps(dict(pull_request=event)), encoding='utf8')
        result = subprocess.check_output(
            [sys.executable, script], text=True, encoding='utf8',
            env=dict(env, GITHUB_EVENT_PATH='event.json', GITHUB_OUTPUT='result'),
        )
        self.assertIn('passed', result)
        self.assertEqual(Path('result').read_text(encoding='utf8'), 'eligible=yes\n')
        # Duplicate check must read submissions/ from sub_base, catching duplicate against zed!
        with self.assertRaisesRegex(ValueError, 'duplicate HTML'):
            validate(self.pr, sub_base, pr_dup)

    def test_dev(self):
        Path('README.md').touch()
        head = self.commit()
        self.assertIn('Development', validate(dict(title='docs', base=dict(ref='main')), self.base, head))
        with self.assertRaises(ValueError):
            validate(self.pr, self.base, head)

    def test_maintainer_delete_on_main(self):
        self.add_bird()
        base = self.commit()
        (self.folder / 'metadata.json').unlink()
        (self.folder / 'pelican.html').unlink()
        self.folder.rmdir()
        Path('README.md').write_text('removed invalid entry\n', encoding='utf8')
        head = self.commit()
        self.assertIn('Development', validate(dict(title='Remove invalid submission', base=dict(ref='main')), base, head))
        # Pelican-titled PRs on main must still be rejected.
        with self.assertRaises(ValueError):
            validate(dict(title='Pelican: test / cli / high', base=dict(ref='main')), base, head)
        # Deletion PRs targeting submissions must still be rejected.
        with self.assertRaises(ValueError):
            validate(dict(self.pr, title='Remove invalid submission'), base, head)
        # Partial single-file deletion on main must be rejected.
        self.git('checkout', '-q', base)
        (self.folder / 'pelican.html').unlink()
        with self.assertRaises(ValueError):
            validate(dict(title='Partial delete', base=dict(ref='main')), base, self.commit())
        # Deleting submissions/.gitkeep on main must be rejected.
        self.git('checkout', '-q', base)
        Path('submissions/.gitkeep').unlink()
        with self.assertRaises(ValueError):
            validate(dict(title='Delete gitkeep', base=dict(ref='main')), base, self.commit())
        # Modifying or adding under submissions/ on main must still be rejected.
        self.git('checkout', '-q', base)
        (self.folder / 'metadata.json').write_text('{}', encoding='utf8')
        with self.assertRaises(ValueError):
            validate(dict(title='Edit submission', base=dict(ref='main')), base, self.commit())
        self.git('checkout', '-q', head)
        self.add_bird(Path('submissions/bob_20261226T120000Z'), html=HTML_ALT)
        with self.assertRaises(ValueError):
            validate(dict(title='Swap submission', base=dict(ref='main')), base, self.commit())

    def test_mixed(self):
        self.add_bird()
        Path('ppm.py').touch()
        with self.assertRaises(ValueError):
            validate(dict(self.pr, title='docs'), self.base, self.commit())

    def test_two_birds(self):
        self.add_bird()
        self.add_bird(Path('submissions/alice_20261226T120000Z'))
        with self.assertRaises(ValueError):
            validate(self.pr, self.base, self.commit())

    def test_old_entry(self):
        self.add_bird()
        base = self.commit()
        (self.folder / 'metadata.json').write_text('{}', encoding='utf8')
        (self.folder / 'pelican.html').unlink()
        with self.assertRaisesRegex(ValueError, '历史'):
            validate(self.pr, base, self.commit())

    def test_link(self):
        self.add_bird()
        rel = f'{self.folder.as_posix()}/pelican.html'
        (self.folder / 'pelican.html').unlink()
        self.git('add', '-A')
        oid = subprocess.check_output(['git', 'hash-object', '-w', '--stdin'],
                                      input=b'metadata.json').decode().strip()
        self.git('update-index', '--add', '--cacheinfo', f'120000,{oid},{rel}')
        self.git('commit', '-qm', 'symlink')
        head = self.git('rev-parse', 'HEAD')
        with self.assertRaisesRegex(ValueError, '普通'):
            validate(self.pr, self.base, head)

    def test_duplicate(self):
        self.add_bird(Path('submissions/zed_20261225T120000Z'))
        base = self.commit()
        self.add_bird()
        head = self.commit()
        self.folder.rename('outside')
        with self.assertRaisesRegex(ValueError, 'duplicate HTML'):
            validate(self.pr, base, head)
