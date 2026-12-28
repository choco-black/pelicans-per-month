import test from 'node:test'
import assert from 'node:assert/strict'
import { matrixLimits, savedMatrix } from './matrix-state.js'

test('full native and projection catalogs fit without consuming manual rows', () => {
  const records = (n, plan) =>
    Array.from({ length: n }, (_, i) => ({
      plan: plan + i,
      group: ['model', 'cli', 'high'],
    }))
  const native = records(42, 'n')
  const extra = records(116, 'p')
  assert.deepEqual(
    matrixLimits([...native, ...native], [...extra, ...native]),
    {
      native: 82,
      total: 198,
    },
  )
})

test('compact sharing preserves sparse overrides and leaves the editor untouched', () => {
  const blank = { model: '', client: '', effort: '' }
  const specific = { ...blank, effort: 'high' }
  const rows = Array.from({ length: 158 }, (_, i) => ({
    plan: 'test-' + i,
    model: 'model',
    client: 'client',
    count: 1,
    cells: Array(20).fill(blank),
  }))
  rows[2].cells[4] = specific
  const value = savedMatrix({ rows, cols: [{ name: 'x' }], mode: 'manual' })
  assert.equal(value.rows.length, 158)
  assert.ok(encodeURIComponent(JSON.stringify(value)).length < 100000)
  assert.equal(value.rows[0].cells, undefined)
  assert.deepEqual(value.rows[2].cells, [null, null, null, null, specific])
  assert.equal(rows[0].cells.length, 20)
  assert.equal(rows[2].cells.length, 20)
})
