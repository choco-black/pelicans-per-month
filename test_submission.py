import contextlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from check_submission import validate, VISUAL
from test_ppm import HTML, batch


ROOT = Path(__file__).resolve().parent


class SubmissionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        self.git('init','-q')
        self.git('config','user.name','test')
        self.git('config','user.email','test@example.invalid')
        Path('submissions').mkdir()
        Path('submissions/.gitkeep').touch()
        self.base = self.commit()
        self.folder = Path('submissions/alice_20261226T110000Z')
        self.m = batch()[0]
        del self.m['author'], self.m['sample']
        self.m.update(version='1',spec='v2')
        self.pr = dict(base=dict(ref='submissions'),user=dict(login='Alice'),title='Pelican: test / cli / high',
                       body='- Spec: v2\r\n- Version: 1\n- Duration-ms: 1000\n'
                            '- Method: single call, start to end\n- Usage: no caching\n'+VISUAL)

    @staticmethod
    def git(*args):
        return subprocess.check_output(['git',*args],text=True).strip()

    def commit(self):
        self.git('add','-A')
        self.git('commit','-qm','test')
        return self.git('rev-parse','HEAD')

    def add_bird(self,folder=None):
        folder = folder or self.folder
        folder.mkdir()
        (folder/'metadata.json').write_text(json.dumps(self.m))
        (folder/'pelican.html').write_bytes(HTML)

    def test_success_and_edits(self):
        self.add_bird()
        head = self.commit()
        self.folder.rename('outside')
        self.assertIn('passed',validate(self.pr,self.base,head))
        for changes in [dict(base=dict(ref='main')),dict(title='wrong'),dict(user=dict(login='Bob')),dict(body=None),
                        *[dict(body=self.pr['body'].replace(a,b)) for a,b in
                          [('1000','1001'),('[x]','[ ]'),('no caching','<usage>'),
                           ('Version: 1','Version: 2'),('v2','v1'),('Method:', 'Other:')]]]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate({**self.pr,**changes},self.base,head)

    def test_draft_and_event(self):
        template = Path('.github/pull_request_template.md')
        template.parent.mkdir()
        template.write_bytes((ROOT/template).read_bytes())
        base = self.commit()
        self.add_bird()
        script = str(ROOT/'check_submission.py')
        draft = subprocess.check_output(['python3',script,'--draft',str(self.folder)],text=True)
        title,body = draft.split('\n',1)
        body = body.replace('<实际客户端调用方式和计时起止点>','CLI start to finish')
        body = body.replace('<如何拆分缓存和推理 Token>','zero cache').replace('[ ]','[x]')
        head = self.commit()
        self.git('checkout','-q',base)
        self.git('fetch','-q','.',head)
        event = dict(self.pr,title=title,body=body,base=dict(sha=base,ref='submissions'),head=dict(sha=head))
        Path('event.json').write_text(json.dumps(dict(pull_request=event)))
        result = subprocess.check_output(['python3',script],text=True,
                                         env=dict(os.environ,GITHUB_EVENT_PATH='event.json',GITHUB_OUTPUT='result'))
        self.assertIn('passed',result)
        self.assertEqual(Path('result').read_text(),'eligible=yes\n')

    def test_dev(self):
        Path('README.md').touch()
        head = self.commit()
        self.assertIn('Development',validate(dict(title='docs',base=dict(ref='main')),self.base,head))
        with self.assertRaises(ValueError):
            validate(self.pr,self.base,head)

    def test_mixed(self):
        self.add_bird()
        Path('ppm.py').touch()
        with self.assertRaises(ValueError):
            validate(dict(self.pr,title='docs'),self.base,self.commit())

    def test_two_birds(self):
        self.add_bird()
        self.add_bird(Path('submissions/alice_20261226T120000Z'))
        with self.assertRaises(ValueError):
            validate(self.pr,self.base,self.commit())

    def test_old_entry(self):
        self.add_bird()
        base = self.commit()
        (self.folder/'metadata.json').write_text('{}')
        (self.folder/'pelican.html').unlink()
        with self.assertRaisesRegex(ValueError,'历史'):
            validate(self.pr,base,self.commit())

    def test_link(self):
        self.add_bird()
        path = self.folder/'pelican.html'
        path.unlink()
        os.symlink('metadata.json',path)
        with self.assertRaisesRegex(ValueError,'普通'):
            validate(self.pr,self.base,self.commit())

    def test_duplicate(self):
        self.add_bird(Path('submissions/zed_20261225T120000Z'))
        base = self.commit()
        self.add_bird()
        head = self.commit()
        self.folder.rename('outside')
        with self.assertRaisesRegex(ValueError,'duplicate HTML'):
            validate(self.pr,base,head)
