import contextlib
import html
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / 'scripts', ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import build_site
import check_submission
import ppm
import relay
if __package__:
    from .test_ppm import HTML, C, P, R, DummySession, fake_eval, batch
else:
    from test_ppm import HTML, C, P, R, DummySession, fake_eval, batch

META = dict(spec='v1', model='model', harness='cli', version='1.0', effort='high', setup='clean',
            duration_ms=3456, usage=dict(input=100, cache_read=0, cache_write=0, output=100))
PRIVATE = b'reader-private@example.invalid'
MAIL_HTML = (HTML.replace(b'<html>', b'<html><head><title>' + PRIVATE + b'</title></head>')
             .replace(b'<svg ', b'<!--' + PRIVATE + b'--><svg aria-label="reader-private" ')
             .replace(b'<g id="ground">',
                      b'<desc>reader-private</desc><defs><linearGradient id="reader-private">'
                      b'<stop offset="0" stop-color="#ffffff"/></linearGradient></defs><g id="ground">')
             .replace(b'fill="#f5f0e1"', b'fill="url(#reader-private)"'))
PARTS = {'pelican.html': MAIL_HTML, 'metadata.json': json.dumps(META).encode()}
OWNER = {'type': 'User', 'id': 23, 'login': 'Owner'}
ANON = 'anon--0123456789abcdef_20261228T100001Z'
METHOD = '独立环境，CLI 默认工具，自查后交付，全程计时'
USAGE = '最终累计量，缓存单列'


def mail(parts):
    msg = EmailMessage()
    msg['From'] = PRIVATE.decode()
    msg['Subject'] = 'private-subject'
    msg.set_content('private-message-body')
    for name, content in parts.items():
        msg.add_attachment(content, maintype='application', subtype='octet-stream', filename=name)
    return msg.as_bytes()


def zipped(parts):
    f = io.BytesIO()
    with zipfile.ZipFile(f, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return f.getvalue()


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


class RelayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.dir = Path(self.tmp)
        self.output = self.dir / 'private-review'
        self.source = self.dir / 'private-mail.eml'
        self.source.write_bytes(mail(PARTS))
        self.enterContext(patch.dict(os.environ))
        for name in ('GITHUB_OUTPUT', 'GITHUB_STEP_SUMMARY', 'PPM_SUBMISSION_EMAIL'):
            os.environ.pop(name, None)

    def fake_browser(self):
        def evaluate(raw, *, preview_dir, sample_id, **kw):
            if preview_dir:
                (preview_dir / f'{sample_id}_strip.png').write_bytes(b'png')
            return fake_eval('pass')
        self.enterContext(patch('ppm.BrowserSession', DummySession))
        self.enterContext(patch('ppm.evaluate_bytes', side_effect=evaluate))

    def prep(self):
        self.fake_browser()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch('relay.command') as cmd:
            relay.prepare(self.source, self.output, METHOD, USAGE)
            cmd.assert_not_called()
        self.assertNotIn('private', out.getvalue())
        return out.getvalue().strip().split()[-1]

    def test_separate_files_zip_and_email(self):
        self.assertEqual(relay.attachments(self.source), PARTS)
        self.source.write_bytes(mail({'private.zip': zipped(PARTS)}))
        self.assertEqual(relay.attachments(self.source), PARTS)
        archive = self.dir / 'packet.zip'
        archive.write_bytes(zipped(PARTS))
        self.assertEqual(relay.attachments(archive), PARTS)
        folder = self.dir / 'files'
        folder.mkdir()
        for k,v in PARTS.items():
            (folder/k).write_bytes(v)
        self.assertEqual(relay.attachments(folder), PARTS)

    def test_limits_and_unexpected_files(self):
        symlink = zipfile.ZipInfo('pelican.html')
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        for extra in ({'../sample': b'no'}, {'metadata.json': b'1' * 4097},
                      {'pelican.html': b'a' * 512001}, {'extra.log': b'private'}):
            files = {**PARTS, **extra}
            with self.assertRaises(ValueError):
                relay.zip_files(zipped(files))
            with self.assertRaises(ValueError):
                relay.from_email(mail(files))
        for name in (symlink, '../pelican.html', 'folder/pelican.html'):
            with self.assertRaises(ValueError):
                relay.zip_files(zipped({name: HTML, 'metadata.json': PARTS['metadata.json']}))
        with self.assertRaises(ValueError):
            relay.from_email(mail({'part.zip': zipped(PARTS), **PARTS}))
        with self.assertRaises(ValueError):
            relay.cleaned({**PARTS, 'metadata.json': b'{"a":0,"a":1}'})
        with self.assertRaises(ValueError):
            relay.cleaned({**PARTS, 'pelican.html': b'<html>invalid</html>'})

    def test_redaction_review_and_consent(self):
        code = self.prep()
        name, files, body, meta = relay.reviewed(self.output, code)
        self.assertEqual(meta, META)
        self.assertEqual(set(files), set(PARTS))
        self.assertRegex(name, r'^anon--[a-f0-9]{16}_\d{8}T\d{6}Z$')
        self.assertIn(check_submission.RELAY, body)
        self.assertIn(check_submission.VISUAL, body)
        self.assertIn(b'url(#gradient',files['pelican.html'])
        for f in self.output.rglob('*'):
            self.assertNotIn('private', f.name)
            if f.is_file():
                self.assertNotIn(b'private', f.read_bytes())
        (self.output / 'PR.md').write_text(body + 'edit', encoding='utf8')
        with patch('relay.command') as command, self.assertRaises(ValueError):
            relay.publish(self.output, code)
        command.assert_not_called()
        for bad in ('a@example.invalid', 'https://example.invalid', 'a\nb', r'C:\logs\identity'):
            with self.assertRaises(ValueError):
                relay.description(META, bad, USAGE)
        self.assertEqual(relay.REPO_ROOT, ROOT)
        with self.assertRaisesRegex(ValueError, '项目目录之外'):
            relay.prepare(self.source, ROOT / '_disallowed_review_dir', METHOD, USAGE)

    def test_only_owner_and_checked_body(self):
        self.fake_browser()
        self.enterContext(contextlib.chdir(self.tmp))
        git('init', '-q')
        git('config','user.name','Test')
        git('config','user.email','test@example.invalid')
        git('commit','-qm','base','--allow-empty')
        base = git('rev-parse','HEAD')
        files = relay.cleaned(PARTS)
        head = relay.public_commit(base, ANON, files, 'Owner', 23)
        pr = dict(user=OWNER, base={'ref':'submissions','repo':{'owner':OWNER}},
                  title=check_submission.title(META),body=relay.description(META,METHOD,USAGE))
        self.assertEqual(check_submission.validate(pr,base,head),'Submission passed')
        for changed in (
            {'user':dict(OWNER, id=987)}, {'user':dict(OWNER, login='Contributor')},
            {'base':{'ref':'submissions'}}, {'base':{'ref':'main','repo':{'owner':OWNER}}},
            {'body':pr['body'].replace(check_submission.RELAY,'')},
        ):
            with self.subTest(change=changed), self.assertRaises(ValueError):
                check_submission.validate({**pr, **changed}, base, head)
        for path in ('metadata.json','pelican.html'):
            altered = {**files, path: PARTS[path]}
            other = relay.public_commit(base, ANON,altered,'Owner',23)
            with self.assertRaisesRegex(ValueError, 'anonymous'):
                check_submission.validate(pr,base,other)
        bad_name=relay.public_commit(base, 'anon--bad_20261228T100000Z',files,'Owner',23)
        with self.assertRaises(ValueError):
            check_submission.validate(pr,base,bad_name)

    def test_publish_local_remote_and_stub_github(self):
        code = self.prep()
        bare = self.dir / 'remote.git'
        repo = self.dir / 'seed'
        git('init','-q','-b','submissions',str(repo))
        git('-C',str(repo),'-c','user.name=Test','-c','user.email=test@example.invalid',
            'commit','--allow-empty','-qm','base')
        git('clone','--quiet','--bare',str(repo),str(bare))
        real_command = relay.command
        requests = []
        def local(args, **kwargs):
            if args[0]=='git':
                return real_command(args, **kwargs)
            self.assertEqual(args[:3],['gh','pr','create'])
            requests.append((args, kwargs['payload']))
            return 'dry-run'
        with patch('relay.REMOTE',bare.as_uri()), patch('relay.identity',return_value=OWNER), \
                patch('relay.command',side_effect=local), contextlib.redirect_stdout(io.StringIO()):
            relay.publish(self.output, code)
        self.assertEqual(len(requests),1)
        args,body=requests[0]
        self.assertIn('--draft',args)
        self.assertEqual(args[args.index('--base')+1],'submissions')
        self.assertNotIn(b'private',body)
        branch=args[args.index('--head')+1]
        public = git('--git-dir',str(bare),'ls-tree','--name-only','-r',branch)
        self.assertEqual(len(public.splitlines()),2)
        self.assertTrue(all(f.startswith('submissions/anon--') for f in public.splitlines()))
        commit = git('--git-dir',str(bare),'log','-1','--format=%ae %ce %s',branch)
        self.assertEqual(commit.count('23+Owner@users.noreply.github.com'),2)
        self.assertNotIn('private',commit)

    def test_anonymous_does_not_inflate_author_count(self):
        rows = [dict(s,author=ppm.ANON_AUTHOR) for s in batch(10)]
        est = ppm.estimate(rows,P,C,R)
        self.assertEqual((est['n'],est['authors'],est['anonymous_samples'],est['confidence']),(10,0,10,'low'))
        rows[0]['author']='one'
        self.assertEqual(ppm.estimate(rows,P,C,R)['confidence'],'low')
        rows[1]['author']='two'
        self.assertEqual(ppm.estimate(rows,P,C,R)['confidence'],'medium')
        self.assertEqual(ppm.estimate(batch(),P,C,R)['authors'],2)
        self.assertNotIn('anonymous_samples',ppm.estimate(batch(),P,C,R))
        self.assertEqual(ppm.estimate(rows,P,C,R)['ppm'],est['ppm'])

    def test_duplicate_after_removing_metadata(self):
        for who, text in [('alice_20261228T100002Z',MAIL_HTML), (ANON,relay.cleaned(PARTS)['pelican.html'])]:
            child=self.dir/'submissions'/who
            child.mkdir(parents=True)
            (child/'metadata.json').write_bytes(ppm.public_metadata(META))
            (child/'pelican.html').write_bytes(text)
        with self.assertRaisesRegex(ValueError,'duplicate HTML'):
            list(ppm.samples(self.dir/'submissions',browser=False))

    def test_mailto_is_opt_in_only_and_label_is_public(self):
        self.assertEqual(build_site.mail_entry(),'')
        os.environ['PPM_SUBMISSION_EMAIL']='a@example.invalid?cc=private@example.invalid'
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(build_site.mail_entry(),'')
        os.environ['PPM_SUBMISSION_EMAIL']='ppm+inbox@example.invalid'
        markup=build_site.mail_entry()
        link=urlsplit(html.unescape(markup.split('href="')[1].split('"')[0]))
        self.assertEqual(link.scheme,'mailto')
        self.assertEqual(link.path,'ppm+inbox@example.invalid')
        self.assertIn('授权',parse_qs(link.query)['body'][0])
        row=dict(batch(1)[0],sample=ANON,author=ppm.ANON_AUTHOR)
        card=build_site.card(row,dict(ranked=[]))
        self.assertIn('匿名',card)
        self.assertNotIn('@匿名',card)
