import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from acceptance import ball,wing,evaluate
from ppm import check_html,report,samples
from test_ppm import HTML,batch,C,P,R
from build_site import preview


class V2(unittest.TestCase):
    def test_cascade(self):
        # Independent global schedule: first yellow throw is right, not left.
        self.assertEqual(ball(10,1),(730,400))
        self.assertEqual(ball(4,1),(835,400))
        for turn in range(12):
            j=turn%3
            i=10*turn
            self.assertEqual(ball(i,j),wing(i,turn%2))
            self.assertEqual(ball(i+12,j)[1],80)
            for frame in range(i+24,i+31):
                self.assertEqual(ball(frame,j),wing(frame,1-turn%2))
        for j in range(3):
            self.assertEqual(ball(0,j),ball(120,j))

    def test_zero_can_exhibit(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp)/'alice_20261226T150000Z'
            d.mkdir()
            m=batch(1)[0]
            del m['author'],m['sample']
            m.update(spec='v2',version='1',duration_ms=None)
            m['usage']['output']=None
            (d/'metadata.json').write_text(json.dumps(m))
            (d/'pelican.html').write_bytes(HTML)
            row,=samples(Path(tmp))
            self.assertEqual(len(row['checks']),14)
            self.assertTrue(all(row['checks'].values()))
            self.assertFalse(row['qualified'])
            self.assertTrue(preview(HTML).startswith('data:image/svg+xml;base64,'))

    def test_gallery_cannot_raise_confidence(self):
        rows=[dict(s,qualified=True) for s in batch(5,2)]
        plans={'test':[dict(P,plan_id='example')]}
        with patch('ppm.upstream',return_value=(dict(C,updatedAt='test'),plans,{'test':R})):
            self.assertEqual(len(report(rows,None)['ranked']),1)
            rows[0].update(qualified=False)
            out=report(rows,None)
            self.assertFalse(out['ranked'])
            self.assertEqual(out['estimates'][0]['n'],4)
            self.assertEqual(len(out['works']),5)
            self.assertEqual(out['gallery'],['0'])

    def test_unsafe_animation(self):
        for fragment in [b'<set/>',b'<animateTransform attributeName="href"/>',b'<foreignObject/>',
                         b'<script/>',b'<g style="display:none"/>']:
            with self.assertRaises(ValueError):
                check_html(HTML.replace(b'</svg>',fragment+b'</svg>'))
