"""Strict, plan-scoped fallback weights for the same real-api-pricing checkout.

Only read JSON and the adopted row. Never import or run upstream scripts.
A catalog price alone cannot create a quota or make a client compatible.
"""
import json
import math
import re
from collections import defaultdict
from pathlib import Path

POINTS = 'derived/points.json'
KIMI_MEMBER = 'kimi-allegretto-k31-pro-coefficients-round1-2026-11-29.json'
KIMI_GO = 'opencode-go-kimi-k31-pro-limit-round2-2026-11-25.json'


def _check(ok):
    if not ok:
        raise ValueError('inconsistent plan evidence')


def _number(n):
    _check(type(n) in (int, float) and math.isfinite(n) and n >= 0)
    return n


def _weights(inp, cached, out, write=0):
    vector = tuple(map(_number, (inp, cached, write, out)))
    _check(inp > 0 and out > 0 and cached <= inp)
    return vector


def _cost(standard, vector):
    return sum(standard.get(key, 0) * n for key, n in zip(
        ('input', 'cache', 'cacheWrite', 'output'), vector, strict=True))


def _points(root, conventions):
    path = root / POINTS
    if not path.exists():
        return {}
    obj = json.loads(path.read_text(encoding='utf8'))
    standard = conventions['standardTokenMix']
    if any(obj['mix'].get(k, 0) != standard.get(k, 0)
           for k in ('input', 'cache', 'cacheWrite', 'output')):
        raise ValueError('points.json and conventions.json token mixes disagree')
    result = defaultdict(list)
    for row in obj['points']:
        if row['billing'] == 'subscription':
            result[row['id']].append(row)
    return result


def _catalog(plan, row, conventions):
    # list_blended_usd_per_mtok uses the *standard* mix even for subscriptions
    # whose quota is denominated in a different workload (e.g. geminiHelium).
    price = row['list_price']
    _check(row['model'] == plan['served_model'] and row['workload'] == plan['workload'])
    _check(row['data_date'] == plan['data_date'] and row['confidence'] == plan['confidence'])
    _check(_number(row['price_usd']) == float(plan['price_usd']))
    _check(math.isclose(_number(row['monthly_yi']) * 1e8, float(plan['monthly_tokens']),
                        rel_tol=0, abs_tol=0.5))
    _check(price['currency'] in ('USD', 'CNY'))
    divisor = _number(conventions['usdPerCny']) if price['currency'] == 'CNY' else 1
    vector = _weights(price['input'], price['cached'], price['output'])
    blended = _cost(conventions['standardTokenMix'], vector) / divisor
    _check(math.isclose(blended, _number(row['list_blended_usd_per_mtok']),
                        rel_tol=0, abs_tol=0.0000500001))
    return vector, 'list_price', POINTS


def _kimi(root, plan, standard):
    pid = plan['plan_id']
    filename = KIMI_MEMBER if pid == 'kimi_allegretto_cn' else KIMI_GO
    _check(filename in plan['source'] or filename in plan['decision_note'])
    path = root / 'data' / 'research' / filename
    record = json.loads(path.read_text(encoding='utf8'))
    model = plan['served_model']
    _check(plan['workload'] == 'standard')
    if pid == 'kimi_allegretto_cn':
        # Actual window coefficients, not the OpenCode Go USD tariff.
        _check(record['target']['planIdCandidate'] == pid)
        entry, = [e for e in record['target']['models'] if e['servedModelCandidate'] == model]
        key = entry['apiModel']
        coef = record['observed']['coefficients'][key]['stated']
        vector = _weights(coef['input'], coef['cacheRead'], coef['output'])
        basis = record['calculation']['results'][key]
        _check(_number(basis['monthlyTokens']) == float(plan['monthly_tokens']))
        _check(math.isclose(_cost(standard, vector), _number(basis['blendedCoefficientPerMTok']),
                            rel_tol=0, abs_tol=0.00000051))
        kind = 'quota_coefficients'
    else:
        item = record['observed']['paidModel']
        _check(pid == 'opencode_go' and item['modelId'] == model)
        rate = item['threePartPrice']
        _check(rate['unit'] == 'USD / MTok')
        vector = _weights(rate['inputPerMTokUsd'], rate['cachedReadPerMTokUsd'],
                          rate['outputPerMTokUsd'], rate['cacheWritePerMTokUsd'])
        # The adopted token quota is rounded to 0.001 hundred million tokens.
        expected = _number(item['monthlyLimitUsd']['go']) * 1e6 / _cost(standard, vector)
        _check(abs(expected - float(plan['monthly_tokens'])) <= 50000)
        kind = 'channel_price'
    return vector, kind, 'data/research/' + filename


def _luna(plan, standard):
    # Use only the three coefficients explicitly printed in the segment
    # valuation and verify them against its published blended price.
    _check(plan['workload'] == 'standard')
    matches = re.findall(
        r'段 worth \$[\d.]+（cache [\d.]+M×\$([\d.]+)＋入[\d.]+M×\$([\d.]+)'
        r'＋出[\d.]+M×\$([\d.]+)）[^；\n]*?标准档混合价\$([\d.]+)/MTok',
        plan['decision_note'])
    match, = matches
    cached, inp, out, blended = map(float, match)
    vector = _weights(inp, cached, out)
    _check(math.isclose(_cost(standard, vector), blended, rel_tol=1e-6))
    return vector, 'subscription_note', 'data/adopted.csv'


def supplement(root: Path, conventions, plans, metered_models, rates):
    """Annotate qualifying subscription rows, never the model-wide rate table."""
    catalog = _points(root, conventions)
    for model, items in plans.items():
        # A rejected or ambiguous metered row must never become usable
        # because of a lower-priority proxy. A verified Kimi plan, however,
        # has its own billing data even if an API baseline exists.
        if model in metered_models and (model != 'kimi-k3.1-pro' or len(rates.get(model, ())) != 1):
            continue
        for plan in items:
            pid = plan['plan_id']
            candidates = catalog.get(f'{pid}::{model}', [])
            try:
                if model == 'kimi-k3.1-pro' and pid in ('kimi_allegretto_cn', 'opencode_go'):
                    evidence = _kimi(root, plan, conventions['standardTokenMix'])
                    if pid == 'opencode_go' and model in metered_models:
                        (api, _), = rates[model]
                        local = evidence[0]
                        for pos in (0, 1, 2):
                            if pos != 2 or api[2]:
                                _check(math.isclose(api[pos] / api[3], local[pos] / local[3]))
                elif model in metered_models:
                    continue
                elif model == 'gpt-6-luna' and pid == 'chatgpt_plus':
                    evidence = _luna(plan, conventions['standardTokenMix'])
                elif len(candidates) == 1 and candidates[0].get('list_price') is not None:
                    evidence = _catalog(plan, candidates[0], conventions)
                else:
                    continue
            except FileNotFoundError:
                # Legacy sparse checkouts can still use a validated API row.
                if model not in metered_models:
                    plan['_rate_error'] = 'unverified plan weights'
                continue
            except (ValueError, TypeError, KeyError, ArithmeticError):
                plan['_rate_error'] = 'unverified plan weights'
                continue
            plan['_rate'] = evidence
