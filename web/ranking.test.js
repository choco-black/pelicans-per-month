import test from 'node:test'
import assert from 'node:assert/strict'
import { entryId, orderedEfforts, rankingFilters, rankRows } from './ranking.js'
import { coverage, modelRole, roleOptions, resolveRole } from './tiers.js'

const base = Object.freeze({
  plan: 'pro_20',
  plan_name: 'Pro 20x',
  group: ['gpt-5.6-luna', 'codex-cli', 'high'],
  usd: 200,
  ppm: 1200,
  pph: 4.625,
  per_usd: 6.002,
})
const fast = {
  ...base,
  group: ['gpt-5.6-luna', 'codex-cli', 'low'],
  ppm: 1000,
  pph: 8.325,
  per_usd: 5.001,
}
const mini = {
  ...base,
  plan: 'mini',
  plan_name: 'Mini',
  usd: 19.99,
  ppm: 440,
  per_usd: 22.014,
}
const rows = Object.freeze([mini, fast, base])
const rank = (options) => rankRows(rows, rankingFilters(rows, options))

test('sort each published metric without mutating the report or losing effort identity', () => {
  assert.deepEqual(
    rank().map((e) => e.row),
    [base, fast, mini],
  )
  assert.deepEqual(
    rank({ metric: 'per_usd' }).map((e) => e.row),
    [mini, base, fast],
  )
  assert.deepEqual(
    rank({ metric: 'pph' }).map((e) => e.row),
    [fast, mini, base],
  )
  assert.notEqual(entryId(fast), entryId(base))
  assert.equal(rank()[1].share, 1000 / 1200)
  assert.equal(rank({ effort: 'low' })[0].share, 1)
})

test('search applies all terms, ignores punctuation and case, and combines exact filters', () => {
  assert.deepEqual(
    rank({ query: '  GPT5.6   codex cli  pro' }).map((e) => e.row),
    [base, fast],
  )
  assert.deepEqual(
    rank({ query: 'gpt-5.6-luna', effort: 'high', ceiling: 19.99 }).map(
      (e) => e.row,
    ),
    [mini],
  )
  assert.deepEqual(rank({ ceiling: 19.98 }), [])
  assert.deepEqual(rank({ effort: 'low', query: 'Mini' }), [])
  assert.equal(rank({ best: true, effort: 'low' })[0].row, fast)
  assert.deepEqual(
    rank({ best: true }).map((e) => e.row),
    [base, mini],
  )
})

test('retain all winners of tied plans and skip places after a tie', () => {
  const tie = { ...base, group: ['b', 'cli', 'high'] }
  const shared = [mini, tie, fast, base]
  const best = rankRows(shared, rankingFilters(shared, { best: true }))
  assert.deepEqual(
    best.map((e) => e.row),
    [tie, base, mini],
  )
  assert.deepEqual(
    best.map((e) => e.place),
    [1, 1, 3],
  )
  assert.deepEqual(
    best.map((e) => e.share),
    [1, 1, 440 / 1200],
  )
  const zero = [{ ...mini, ppm: 0 }]
  assert.equal(rankRows(zero, rankingFilters(zero))[0].share, 0)
})

test('separate model roles before choosing a winner, regardless of throughput or effort', () => {
  const main = {
    ...base,
    group: ['gpt-6.3-astra', 'codex-cli', 'low'],
    ppm: 70,
  }
  const quick = {
    ...base,
    group: ['gpt-6-luna', 'codex-cli', 'max'],
    ppm: 8000,
  }
  const unknown = {
    ...base,
    group: ['unlisted-luna', 'codex-cli', 'high'],
    ppm: 9999,
  }
  const sample = [quick, main, unknown]
  const filtered = (config) =>
    rankRows(sample, rankingFilters(sample, config)).map((e) => e.row)
  assert.deepEqual(filtered({ best: true }), [main])
  assert.deepEqual(filtered({ role: 'fast', best: true }), [quick])
  assert.deepEqual(filtered({ role: 'all' }), [unknown, quick, main])
  assert.deepEqual(filtered({ role: 'unknown' }), [unknown])
  assert.deepEqual(filtered({ role: 'main', effort: 'max' }), [])
  assert.deepEqual(filtered({ role: 'made-up' }), [main])
  assert.equal(modelRole('kimi-k3.2-flash'), 'fast')
  assert.equal(modelRole('gemini-4-neon'), 'main')
  assert.equal(modelRole('minimax-m4'), 'main')
  assert.equal(modelRole('future-pro'), 'unknown')
  assert.equal(resolveRole(['future-pro']), 'all')
  assert.deepEqual(
    roleOptions(['gpt-6-luna', 'gemini-4-neon', 'future-pro']).map((r) => r[0]),
    ['main', 'fast', 'unknown', 'all'],
  )
})

test('coverage keeps unpriced works available and never counts cross-client estimates as ranked plans', () => {
  const id = 'gpt-6.3-astra'
  const model = base.group[0]
  const works = [
    { model, sample: 'a' },
    { model: id, sample: 'b' },
    { model: 'x', sample: 'c' },
  ]
  const items = coverage({
    galleryWorks: works,
    ranked: [base, fast],
    projections: [{ group: ['x', 'other', 'high'], plan: 'new' }],
    skipped: [{ group: [id, 'codex-cli', 'high'], reason: 'no subscription' }],
  })
  assert.equal(items[0].model, model)
  assert.equal(items[0].plans, 1)
  assert.deepEqual(items[0].works, [works[0]])
  assert.equal(items.find((m) => m.model === id).reason, '暂无匹配的订阅额度')
  assert.equal(items.find((m) => m.model === 'x').plans, 0)
  assert.equal(items.find((m) => m.model === 'x').reason, '仅有跨客户端估算')
})

test('invalid saved filters cannot supply metrics, scores, or unsupported choices', () => {
  const bad = {
    metric: 'speed_ratio',
    query: {},
    effort: 'missing',
    ceiling: -10,
    best: 'yes',
    ppm: 99999,
  }
  assert.deepEqual(rankingFilters(rows, bad), rankingFilters(rows))
  assert.equal(rank({ query: 'x'.repeat(120) }).length, 0)
  assert.equal(
    rankingFilters(rows, { query: 'x'.repeat(120) }).query.length,
    100,
  )
  assert.deepEqual(
    orderedEfforts([
      'xhigh',
      'low',
      'max',
      'high',
      'high',
      'special',
      'medium',
    ]),
    ['low', 'medium', 'high', 'xhigh', 'max', 'special'],
  )
  assert.deepEqual(rankRows([], rankingFilters([], null)), [])
})

test('new model roles and missing client coverage stay separate from missing prices', () => {
  assert.equal(modelRole('grok-4.6'), 'main')
  assert.equal(modelRole('grok-4.7'), 'main')
  for (const id of ['hy4', 'glm-5.3']) {
    assert.equal(modelRole(id), 'main')
    assert.equal(modelRole(id + '-flash'), 'fast')
  }
  const rows = coverage({
    ranked: [],
    galleryWorks: [{ model: 'minimax-m4', sample: 'test' }],
    skipped: [
      {
        group: ['minimax-m4', 'mcode', 'high'],
        reason: 'missing or ambiguous weights',
        client_matched: false,
      },
    ],
  })
  assert.equal(rows[0].reason, '暂无同客户端套餐')
})

test('ascending display preserves places, ties, bar scale and plan winners', () => {
  assert.deepEqual(
    rank({ ascending: true, best: true }).map(({ row, place, share }) => [
      row, place, share,
    ]),
    [[mini, 2, 440 / 1200], [base, 1, 1]],
  )
  assert.deepEqual(
    rank({ ascending: true, metric: 'pph' }).map(({ row, place }) => [row, place]),
    [[mini, 2], [base, 2], [fast, 1]],
  )
})

test('exact model and client filters combine and survive sharing', () => {
  const data = [
    ...rows,
    { ...mini, group: ['gpt-5.6-luna', 'codex', 'high'] },
    { ...mini, group: ['gpt-5.6-luna-plus', 'codex-cli', 'high'] },
  ]
  const state = rankingFilters(data, {
    role: 'all',
    model: 'gpt-5.6-luna',
    client: 'codex-cli',
    effort: 'high',
    ascending: true,
  })
  const restored = rankingFilters(data, JSON.parse(JSON.stringify(state)))
  assert.deepEqual(rankRows(data, restored).map((e) => e.row), [mini, base])
  assert.deepEqual(
    rankingFilters(data, { model: 'missing', client: 'bad', ascending: 'true' }),
    rankingFilters(data),
  )
})
