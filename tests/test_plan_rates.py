"""Coverage, provenance and isolation of non-metered subscription weights."""
import csv
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / 'scripts', ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from plan_rates import KIMI_GO, KIMI_MEMBER, POINTS
from ppm import report, upstream
if __package__:
    from .test_ppm import C, P, batch
else:
    from test_ppm import C, P, batch


def plan(model, pid='opencode_go', **kwargs):
    item = dict(P, plan_id=pid, plan_name=pid, billing='subscription', served_model=model,
                source='', decision_note='', real_usd_per_mtok='20')
    return dict(item, **kwargs)


def metered(model, price='0.294', note='标价 cached 0.2/in 2/out 10 × 标准'):
    return plan(model, 'api', billing='metered', decision_note=note, real_usd_per_mtok=price)


def point(row, **changes):
    item = dict(id=row['plan_id'] + '::' + row['served_model'], model=row['served_model'],
                billing='subscription', data_date=row['data_date'], confidence=row['confidence'],
                price_usd=float(row['price_usd']), monthly_yi=float(row['monthly_tokens']) / 1e8,
                workload=row['workload'], list_blended_usd_per_mtok=0.294,
                list_price=dict(input=2, cached=0.2, output=10, currency='USD'))
    return dict(item, **changes)


def work(model, client='opencode', index=0):
    sample = batch(index + 1)[index]
    return dict(sample, model=model, harness=client, qualified=True)


class PlanRateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.data = self.root / 'data'
        self.research = self.data / 'research'
        self.research.mkdir(parents=True)
        (self.root / 'derived').mkdir()
        self.c = dict(C, updatedAt='2026-12-28', usdPerCny=7,
                      geminiHeliumTokenMix=dict(input=.095,cache=.90,output=.005))

    def write(self, plans, points=None, mix=None, baseline=True):
        (self.data / 'conventions.json').write_text(json.dumps(self.c),encoding='utf8')
        with (self.data / 'adopted.csv').open('w',encoding='utf8',newline='') as f:
            writer = csv.DictWriter(f,fieldnames=plans[0].keys())
            writer.writeheader()
            writer.writerows(plans)
            if baseline:
                writer.writerow(metered('baseline'))
        if points is not None:
            obj = dict(mix=mix or C['standardTokenMix'],points=points)
            (self.root / POINTS).write_text(json.dumps(obj),encoding='utf8')

    def test_list_price_is_plan_scoped_with_real_workload_and_preserves_exact_math(self):
        p = plan('gemini-4-helium', 'google_ai_pro_us', workload='geminiHelium')
        q = plan('gemini-4-helium', 'google_ai_ultra_5x_us', workload='geminiHelium')
        entry = point(p,list_price=dict(input=1.5,cached=.075,output=7.5,currency='USD'),
                      list_blended_usd_per_mtok=.1477)
        self.write([p,q],[entry],baseline=False)
        r = report([work('gemini-4-helium','agy-cli')],self.root)
        item, = r['ranked']
        self.assertEqual(item['weight_source'],'list_price')
        self.assertEqual(item['weight_evidence'],POINTS)
        self.assertEqual(item['ppm'],275)
        self.assertEqual(item['ppm_ratio'],['275','1'])
        self.assertEqual(item['standard_mix'],(.095,.90,0,.005))
        self.assertEqual(item['confidence'],'low')
        self.assertEqual(r['skipped'][0]['plan'],q['plan_id'])

    def test_reject_conflicts_stale_files_and_invalid_prices(self):
        p = plan('glm-5.3')
        bad = [dict(model='other'), dict(workload='other'), dict(data_date='different'),
               dict(price_usd=0),dict(monthly_yi=1),dict(list_blended_usd_per_mtok=99),
               dict(list_price=dict(input=2,cached=None,output=10,currency='USD')),
               dict(list_price=dict(input=True,cached=.2,output=10,currency='USD')),
               dict(list_price=dict(input=0,cached=.2,output=10,currency='USD')),
               dict(list_price=dict(input=2,cached=.2,output=10,currency='ABC'))]
        for changes in bad:
            with self.subTest(changes=changes):
                self.write([p],[point(p,**changes)])
                result = report([work('glm-5.3')],self.root)
                self.assertFalse(result['ranked'])
                self.assertEqual(result['skipped'][0]['reason'],'unverified plan weights')
        self.write([p],[point(p),point(p)])
        self.assertFalse(report([work('glm-5.3')],self.root)['ranked'])
        self.write([p],[point(p)],mix={'input':.5,'cache':.49,'output':.01})
        with self.assertRaisesRegex(ValueError,'disagree'):
            upstream(self.root)

    def test_existing_metered_wins_and_ambiguous_invalid_or_missing_write_cannot_fall_back(self):
        p = plan('model')
        conflict = metered('model','0.344','标价 cached 0.2/in 4/out 10 × 标准')
        self.write([p,conflict],[point(p)])
        item, = report([work('model')],self.root)['ranked']
        self.assertEqual(item['weights'],(4.,.2,0.,10.))
        self.assertEqual(item['weight_source'],'metered')
        for meters in ([metered('model'),conflict],[metered('model','0.5')]):
            self.write([p,*meters],[point(p)])
            self.assertFalse(report([work('model')],self.root)['ranked'])
        writer = work('model')
        writer['usage']['cache_write']=25
        self.write([p],[point(p)])
        r=report([writer],self.root)
        self.assertEqual(r['skipped'][0]['reason'],'unpriced cache writes')
        self.assertFalse(r['ranked'])

    def test_kimi_distinct_plans_reject_wrong_or_missing_evidence(self):
        model='kimi-k3.1-pro'
        member=plan(model,'kimi_allegretto_cn',source=KIMI_MEMBER,monthly_tokens='1274000000')
        channel=plan(model,source=KIMI_GO,monthly_tokens='204100000')
        entry={'modelId':model, 'monthlyLimitUsd':{'go':60},
               'threePartPrice':dict(inputPerMTokUsd=2, cachedReadPerMTokUsd=.2,
                                     outputPerMTokUsd=10,cacheWritePerMTokUsd=2,unit='USD / MTok')}
        detail={'target':{'planIdCandidate':member['plan_id'],
                          'models':[{'servedModelCandidate':model,'apiModel':'k3.1-pro'}]},
                'observed':{'coefficients':{'k3.1-pro':{'stated':dict(input=.281,cacheRead=.001407,output=2.247)}}},
                'calculation':{'results':{'k3.1-pro':dict(monthlyTokens=1274000000,blendedCoefficientPerMTok=.019625)}}}
        self.write([member,channel])
        rows=[work(model,'kimi-code'),work(model,'opencode',1)]
        self.assertFalse(report(rows,self.root)['ranked'])
        (self.research/KIMI_GO).write_text(json.dumps({'observed':{'paidModel':entry}}),encoding='utf8')
        (self.research/KIMI_MEMBER).write_text(json.dumps(detail),encoding='utf8')
        result=report(rows,self.root)
        ranks={r['plan']:r for r in result['ranked']}
        self.assertEqual(len(result['projections']),2)
        self.assertEqual(ranks['kimi_allegretto_cn']['weights'],(.281,.001407,0,2.247))
        self.assertEqual(ranks['opencode_go']['weights'],(2,.2,2,10))
        self.assertEqual(ranks['opencode_go']['samples'],[rows[1]['sample']])
        self.assertEqual(ranks['kimi_allegretto_cn']['samples'],[rows[0]['sample']])
        # Adding an OpenCode API row upstream must not reprice the membership.
        self.write([member, channel, metered(model)])
        self.assertEqual(report(rows, self.root)['ranked'], result['ranked'])
        self.write([member, channel, metered(model, '0.344', '标价 cached 0.2/in 4/out 10 × 标准')])
        self.assertEqual([r['plan'] for r in report(rows,self.root)['ranked']],['kimi_allegretto_cn'])
        self.write([dict(member,monthly_tokens='1200000000'),dict(channel,monthly_tokens='999999')])
        self.assertFalse(report(rows,self.root)['ranked'])

    def test_luna_segment_is_verified_and_never_fills_a_different_plan(self):
        model='gpt-6-luna'
        note='段 worth $2.0293（cache 133.76M×$0.01＋入3.13M×$0.1＋出0.76M×$0.5）÷6%×4周＝$135.28 ÷标准档混合价$0.0147/MTok'
        p=plan(model,'chatgpt_plus',decision_note=note)
        q=plan(model,'chatgpt_pro_10x',decision_note=note)
        self.write([p,q])
        item,=report([work(model,'codex-cli')],self.root)['ranked']
        self.assertEqual(item['weight_source'],'subscription_note')
        self.assertEqual(item['weights'],(.1,.01,0,.5))
        for note2 in [note.replace('0.0147','0.0167'),note+note,'']:
            self.write([dict(p,decision_note=note2)])
            self.assertFalse(report([work(model,'codex-cli')],self.root)['ranked'])

    def test_mcode_exact_plan_no_cross_client_credit(self):
        model='deepseek-v4.1-flash'
        native='minimax_m_plan_go_cn_annual_offpeak'
        self.write([plan(model,native),plan(model,native+'-other'),plan(model),metered(model)])
        out=report([work(model,'mcode')],self.root)
        self.assertEqual([r['plan'] for r in out['ranked']],[native])
        self.assertEqual({r['plan'] for r in out['projections']},{native+'-other','opencode_go'})
        self.write([plan('minimax-m4')])
        result=report([work('minimax-m4','mcode')],self.root)
        self.assertFalse(result['skipped'][0]['client_matched'])
        self.assertFalse(result['ranked'])

    def test_no_subscription_no_inferred_row_and_cannot_override_eligibility(self):
        p=plan('model')
        self.write([p],[point(p)])
        rows=[work('other'),dict(work('model',index=1),setup='custom'),
              dict(work('model',index=2),qualified=False)]
        result=report(rows,self.root)
        self.assertEqual(result['ranked'],[])
        self.assertEqual(result['skipped'],[dict(group=('other','opencode','high'),reason='no subscription')])
        self.assertEqual(len(result['gallery']),3)
