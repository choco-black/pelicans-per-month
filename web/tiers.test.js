import test from 'node:test'
import assert from 'node:assert/strict'
import {
  inRole,
  modelRole,
  normalizeRole,
  resolveRole,
  roleName,
  roleNames,
  roleOptions,
} from './tiers.js'

const LIVE_FLAGSHIP = [
  'claude-opus-5.6',
  'gemini-4-carbon',
  'gemini-4-neon',
  'glm-5.3',
  'gpt-6.2-sol',
  'gpt-6.3-astra',
  'grok-4.6',
  'grok-4.7',
  'hy4',
  'kimi-k3.1-pro',
  'minimax-m4',
  'subq-savant-1.5',
]

const LIVE_FAST = [
  'deepseek-v4.1-flash',
  'gemini-4-helium',
  'gemini-4-hydrogen',
  'glm-5.3-flash',
  'gpt-5.6-luna',
  'gpt-6-luna',
  'hy4-flash',
  'kimi-k3.2-flash',
  'minimax-m3.1-flash',
  'muse-ember-1.1',
]

test('all 22 live models classify cleanly into flagship or fast with zero unknown', () => {
  assert.equal(LIVE_FLAGSHIP.length + LIVE_FAST.length, 22)
  for (const id of LIVE_FLAGSHIP) {
    assert.equal(modelRole(id), 'flagship', `${id} should be flagship`)
    assert.equal(roleName(id), '旗舰主力')
  }
  for (const id of LIVE_FAST) {
    assert.equal(modelRole(id), 'fast', `${id} should be fast`)
    assert.equal(roleName(id), '轻量快速')
  }
})

test('explicit upcoming models and smart regex fallback classify reliably', () => {
  for (const id of [
    'claude-opus-5.5',
    'claude-opus-5',
    'claude-opus-4.8',
    'claude-sonnet-5.5',
    'claude-sonnet-5',
    'claude-fable-5.2',
    'claude-fable-5.1',
    'claude-fable-5',
    'glm-5.4',
    'qwen4-max',
    'step-5',
    'mimo-v2.6-pro',
  ]) {
    assert.equal(modelRole(id), 'flagship', `${id} explicit flagship`)
  }
  for (const id of ['claude-haiku-5.5', 'mimo-v2.6-flash', 'qwen3.8-flash']) {
    assert.equal(modelRole(id), 'fast', `${id} explicit fast`)
  }

  // Fallback patterns: fast
  for (const id of [
    'future-flash',
    'gpt-7-mini',
    'nova-lite-2',
    'claude-haiku-6.0',
    'gpt-7-luna',
    'gemini-5-helium',
    'gemini-5-hydrogen',
    'edge-nano-1',
    'coder-fast-2',
  ]) {
    assert.equal(modelRole(id), 'fast', `${id} fallback fast`)
  }

  // Fallback patterns: flagship
  for (const id of [
    'claude-opus-6.0',
    'claude-sonnet-6',
    'claude-fable-6.1',
    'gpt-7-astra',
    'gpt-7-sol',
    'gemini-5-neon',
    'gemini-5-carbon',
    'future-pro',
    'qwen5-max',
  ]) {
    assert.equal(modelRole(id), 'flagship', `${id} fallback flagship`)
  }

  // Fast patterns take precedence over flagship patterns
  for (const id of ['claude-opus-mini', 'future-pro-flash', 'qwen5-max-lite']) {
    assert.equal(modelRole(id), 'fast', `${id} fast beats flagship`)
  }

  // Boundary safety: non-matching identifiers stay unknown
  for (const id of ['proton-1', 'maximize-2', 'fastidious-3', 'mystery-v1', '']) {
    assert.equal(modelRole(id), 'unknown', `${id} should stay unknown`)
  }

  // Case-insensitive lookup
  assert.equal(modelRole('Claude-Opus-5.6'), 'flagship')
  assert.equal(modelRole('  MUSE-EMBER-1.1  '), 'fast')
})

test('resolveRole defaults to all and maps legacy main alias to flagship', () => {
  const ids = ['claude-opus-5.6', 'gpt-6-luna']
  assert.equal(resolveRole(ids), 'all')
  assert.equal(resolveRole(ids, undefined), 'all')
  assert.equal(resolveRole(ids, 'made-up'), 'all')
  assert.equal(resolveRole(ids, 'main'), 'flagship')
  assert.equal(resolveRole(ids, 'flagship'), 'flagship')
  assert.equal(resolveRole(ids, 'fast'), 'fast')
  assert.equal(resolveRole(ids, 'unknown'), 'unknown')
  assert.equal(resolveRole(ids, 'all'), 'all')

  assert.equal(normalizeRole('main'), 'flagship')
  assert.equal(normalizeRole('invalid'), null)
  assert.equal(inRole('claude-opus-5.6', 'main'), true)
  assert.equal(inRole('gpt-6-luna', 'main'), false)
  assert.equal(inRole('gpt-6-luna', 'all'), true)

  assert.deepEqual(roleNames, {
    all: '全部',
    flagship: '旗舰主力',
    fast: '轻量快速',
    unknown: '未分类',
  })

  assert.deepEqual(
    roleOptions(['gpt-6-luna', 'gemini-4-neon', 'mystery-v1']),
    [
      ['all', '全部'],
      ['flagship', '旗舰主力'],
      ['fast', '轻量快速'],
      ['unknown', '未分类'],
    ],
  )
  assert.deepEqual(
    roleOptions(['gpt-6-luna', 'gemini-4-neon'], '全部模型'),
    [
      ['all', '全部模型'],
      ['flagship', '旗舰主力'],
      ['fast', '轻量快速'],
    ],
  )
})
