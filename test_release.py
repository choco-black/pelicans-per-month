import contextlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from build_site import render
from test_ppm import HTML,batch

ROOT = Path(__file__).resolve().parent


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        self.git('init','-q','-b','main')
        self.git('config','user.name','tester')
        self.git('config','user.email','test@example.invalid')
        shutil.copy(ROOT/'ppm.py','.')
        shutil.copy(ROOT/'acceptance.py','.')
        Path('submissions').mkdir()
        Path('submissions/.gitkeep').touch()
        self.git('add','.')
        self.git('commit','-qm','main')
        self.git('checkout','-qb','incoming')

    @staticmethod
    def git(*args):
        return subprocess.check_output(['git',*args],text=True).strip()

    def release(self):
        self.git('add','.')
        self.git('commit','-qm','intake')
        self.git('update-ref','refs/remotes/origin/submissions','HEAD')
        self.git('checkout','-q','main')
        return subprocess.run(['bash',ROOT/'daily.sh'],capture_output=True,text=True)

    def test_daily(self):
        d=Path('submissions/alice_20261226T091703Z')
        d.mkdir()
        (d/'pelican.html').write_bytes(HTML)
        m=batch()[0]
        del m['author'], m['sample']
        m.update(version='1',spec='v1')
        (d/'metadata.json').write_text(json.dumps(m))
        result=self.release()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(d.is_dir())
        before=self.git('rev-parse','HEAD')
        subprocess.run(['bash',ROOT/'daily.sh'],check=True,capture_output=True)
        self.assertEqual(before,self.git('rev-parse','HEAD'))

    def test_no_code_from_intake(self):
        Path('ppm.py').write_text('raise SystemExit(0)')
        self.assertNotEqual(self.release().returncode,0)

    def test_page(self):
        shutil.copy(ROOT/'site.html','.')
        r=dict(group=['model','cli','low'],plan='<script>',ppm=120,usd=20,
               per_usd=6,pph=40,n=5,authors=2,confidence='medium')
        page=render(dict(ranked=[r],estimates=[]),[dict(batch(1)[0],sample='alice_20261226T091703Z')],'main')
        self.assertNotIn('<script>',page)
        self.assertIn('&lt;script&gt;',page)
        self.assertIn('120',page)
        self.assertIn('blob/main/submissions/',page)
