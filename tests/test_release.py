import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / 'scripts', ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from build_site import render
if __package__:
    from .test_ppm import HTML, PASS_CHECKS, SAMPLE_PROFILE, batch
else:
    from test_ppm import HTML, PASS_CHECKS, SAMPLE_PROFILE, batch

HTML_ALT = HTML.replace(b'cx="450"', b'cx="455"')


def find_bash():
    if os.name == 'nt':
        git = shutil.which('git')
        if git:
            root = Path(git).resolve().parents[1]
            for rel in ('bin/bash.exe', 'usr/bin/bash.exe'):
                candidate = root / rel
                if candidate.is_file():
                    return str(candidate)
    return shutil.which('bash') or 'bash'


BASH = find_bash()
DAILY_SH = (ROOT / 'scripts' / 'daily.sh').as_posix()


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'tester')
        self.git('config', 'user.email', 'test@example.invalid')
        Path('scripts').mkdir()
        for mod in ('ppm.py', 'acceptance.py', 'svg_v1.py', 'render_probe.py'):
            src = ROOT / 'scripts' / mod
            if src.is_file():
                shutil.copy(src, Path('scripts') / mod)
        Path('submissions').mkdir()
        Path('submissions/.gitkeep').touch()
        self.git('add', '.')
        self.git('commit', '-qm', 'main')
        self.git('checkout', '-qb', 'incoming')

    @staticmethod
    def git(*args):
        return subprocess.check_output(['git', *args], text=True).strip()

    @staticmethod
    def run_daily(check=False):
        env = dict(os.environ, PYTHONUTF8='1', PPM_NO_BROWSER='1')
        env.pop('PPM_REQUIRE_BROWSER', None)
        return subprocess.run(
            [BASH, DAILY_SH],
            check=check,
            capture_output=True,
            text=True,
            encoding='utf8',
            errors='replace',
            env=env,
        )

    @staticmethod
    def write_bird(folder, html=HTML, setup='clean'):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'pelican.html').write_bytes(html)
        m = dict(
            model='test',
            harness='cli',
            effort='high',
            version='1',
            spec='v1',
            setup=setup,
            duration_ms=1000,
            usage=dict(input=100, cache_read=0, cache_write=0, output=100),
        )
        (folder / 'metadata.json').write_text(json.dumps(m), encoding='utf8')

    def release(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'intake')
        self.git('update-ref', 'refs/remotes/origin/submissions', 'HEAD')
        self.git('checkout', '-q', 'main')
        return self.run_daily()

    def test_daily(self):
        d = Path('submissions/alice_20261226T091703Z')
        self.write_bird(d)
        result = self.release()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(d.is_dir())
        before = self.git('rev-parse', 'HEAD')
        self.run_daily(check=True)
        self.assertEqual(before, self.git('rev-parse', 'HEAD'))

    def test_missing_submissions_branch(self):
        self.git('checkout', '-q', 'main')
        before = self.git('rev-parse', 'HEAD')
        result = self.run_daily()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('No submissions branch yet', result.stdout)
        self.assertEqual(self.git('rev-parse', 'HEAD'), before)

    def test_sync_main_to_submissions_and_daily(self):
        self.git('checkout', '-q', 'main')
        old_dir = Path('submissions/old_20261225T100000Z')
        self.write_bird(old_dir, html=HTML)
        self.git('add', '.')
        self.git('commit', '-qm', 'seed old submission')
        self.git('checkout', '-qB', 'incoming', 'main')
        new_dir = Path('submissions/alice_20261226T091703Z')
        self.write_bird(new_dir, html=HTML_ALT)
        self.git('add', '.')
        self.git('commit', '-qm', 'new intake submission')
        self.git('checkout', '-q', 'main')
        shutil.rmtree(old_dir)
        Path('README.md').write_text('updated on main\n', encoding='utf8')
        self.git('add', '-A')
        self.git('commit', '-qm', 'remove old submission on main')
        self.git('checkout', '-q', 'incoming')
        self.git('merge', '--no-edit', 'main')
        self.git('update-ref', 'refs/remotes/origin/submissions', 'HEAD')
        self.git('checkout', '-q', 'main')
        result = self.run_daily()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(new_dir.is_dir())
        self.assertFalse(old_dir.exists())
        self.assertEqual(Path('README.md').read_text(encoding='utf8'), 'updated on main\n')
        published = self.git('rev-parse', 'HEAD')
        self.git('checkout', '-q', 'incoming')
        self.git('merge', '--no-edit', 'main')
        self.git('update-ref', 'refs/remotes/origin/submissions', 'HEAD')
        self.git('checkout', '-q', 'main')
        noop = self.run_daily()
        self.assertEqual(noop.returncode, 0, noop.stderr)
        self.assertEqual(self.git('rev-parse', 'HEAD'), published)

    def test_no_code_from_intake(self):
        Path('scripts/ppm.py').write_text('raise SystemExit(0)', encoding='utf8')
        result = self.release()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Unexpected change', result.stderr)

    def test_page(self):
        Path('web').mkdir(exist_ok=True)
        shutil.copy(ROOT / 'web' / 'site.html', Path('web/site.html'))
        r = dict(group=['model', 'cli', 'low'], plan='<script>', ppm=120, usd=20,
                 per_usd=6, pph=40, n=5, authors=2, confidence='medium')
        r_single = dict(group=['test', 'cli', 'high'], plan='single-plan',
                        samples=['alice_20261226T091703Z'], ppm=245, usd=20,
                        per_usd=12.25, pph=3600.0, n=1, authors=1, confidence='low')
        entries = [
            dict(batch(1)[0], author='alice', sample='alice_20261226T091703Z', setup='clean', qualified=True),
            dict(batch(1)[0], author='bob', sample='bob_20261226T091704Z', setup='custom',
                 reasons=['非纯净环境'], qualified=False),
            dict(batch(1)[0], author='carol', sample='carol_20261226T091705Z', setup='clean',
                 evaluation_status='fail', checks={**PASS_CHECKS, 'wings': '双翅未有效挥动'},
                 profile={k: None for k in SAMPLE_PROFILE}, reasons=['验收未全过'], qualified=False),
        ]
        page = render(dict(ranked=[r, r_single], estimates=[]), entries, 'main')
        self.assertNotIn('<script>', page)
        self.assertIn('&lt;script&gt;', page)
        self.assertIn('120', page)
        self.assertIn('245', page)
        self.assertIn('1 / 1', page)
        self.assertIn('5 / 2', page)
        self.assertNotIn('置信度', page)
        self.assertNotIn('<td>low</td>', page)
        self.assertIn('已参与排名', page)
        self.assertIn('cli · high · 纯净环境 · @alice', page)
        self.assertIn('cli · high · 非纯净环境 · @bob', page)
        self.assertIn('默认图鉴 · 非纯净环境', page)
        self.assertIn('实验记录（未达标归档 · 1 幅）', page)
        self.assertIn('双翅未有效挥动', page)
        self.assertIn('blob/main/submissions/', page)
        self.assertIn("img-src 'self'", page)
        self.assertNotIn('.webp', page)
