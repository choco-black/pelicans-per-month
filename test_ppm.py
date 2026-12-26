import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from ppm import check_html, confidence, estimate, report, samples, upstream
import json

C = {'standardTokenMix':dict(input=.025,cache=.97,output=.005)}
P = dict(workload='standard',unmetered='',promo_until='',price_usd='20',
         monthly_tokens='1000000',confidence='high',data_date='2026-12-25')
R = {((2,.2,0,10),'high')}
HTML = b'<html><body style="margin:0"><svg xmlns="http://www.w3.org/2000/svg" width="1200" height="900" viewBox="0 0 1200 900"><path d="M0 0"/></svg></body></html>'


def batch(n=5,k=2):
    return [dict(author=str(i%k),duration_ms=1000,model='test',harness='cli',effort='high',
                 sample=str(i),usage=dict(input=100,cache_read=0,cache_write=0,output=100))
            for i in range(n)]


class Tests(unittest.TestCase):
    def test_math(self):
        b=batch()
        b[-1]['usage']['output']=99999
        r=estimate(b,P,C,R)
        self.assertEqual((r['ppm'],r['per_usd'],r['pph'],r['confidence']),(245,12.25,3600,'medium'))

    def test_levels(self):
        for n,k,t in [(2,2,0),(3,1,1),(5,1,1),(5,2,2),(10,2,2),(10,3,3)]:
            self.assertEqual(confidence(batch(n,k),[1]*n),t)
        self.assertEqual(confidence(batch(),[1,1,2,3,3]),1)
        self.assertEqual(confidence(batch(),[1,1,2,2,2]),2)
        self.assertFalse(estimate(batch(),dict(P,confidence='low'),C,R)['ranked'])

    def test_refuse_unknown(self):
        for key in [dict(workload='measured'),dict(unmetered='true'),dict(promo_until='2026-12-31')]:
            with self.assertRaises(ValueError):
                estimate(batch(),dict(P,**key),C,R)
        with self.assertRaises(ValueError):
            estimate(batch(),P,C,set())

    def test_html(self):
        check_html(HTML)
        for bad in [b'<script/>',b'<image/>',b'<g onclick="x"/>',b'<path fill="url(https://example.org)"/>']:
            with self.assertRaises(ValueError):
                check_html(HTML.replace(b'</svg>', bad+b'</svg>'))

    def test_submission(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            d=root/'alice_20261226T091703Z'
            d.mkdir()
            m=batch()[0]
            del m['author'],m['sample']
            m.update(version='1',spec='v1')
            (d/'pelican.html').write_bytes(HTML)
            (d/'metadata.json').write_text(json.dumps(m))
            self.assertEqual(list(samples(root))[0]['author'],'alice')
            m['usage']['input']=-1
            (d/'metadata.json').write_text(json.dumps(m))
            with self.assertRaises(ValueError):
                list(samples(root))

    def test_real_data(self):
        root=Path('.rap')
        if not root.exists():
            self.skipTest('optional upstream checkout')
        _,p,r=upstream(root)
        entries=[dict(s,model=model,qualified=True) for model in p for s in batch()]
        out=report(entries,root)
        self.assertTrue(out['ranked'])
        self.assertTrue(out['skipped'])
        entries[0]['usage']['input']=None
        self.assertIn('0',report(entries,root)['gallery'])
