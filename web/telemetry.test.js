import test from 'node:test'
import assert from 'node:assert/strict'
import {
  formatMetric,
  telemetrySummary,
  telemetrySection,
  telemetryFold,
} from './telemetry.js'

test('continuous physical telemetry formats units accurately and never fakes 0 for unmeasurable values', () => {
  assert.equal(formatMetric('wing_sweep_r', 1.426), '1.43 R')
  assert.equal(formatMetric('ball_airborne_ratio', 0.7254), '72.5%')
  assert.equal(formatMetric('max_simultaneous_airborne', 3), '3 球')
  assert.equal(formatMetric('mean_simultaneous_airborne', 1.854), '1.85 球')
  assert.equal(formatMetric('velocity_smoothness_r_per_s', 0.182), '0.18 R/s')
  assert.equal(formatMetric('post_catch_wing_response_r', 0.244), '0.24 R')
  assert.equal(formatMetric('wheel_radius_px', 118.44), '118.4 px')

  // Unmeasurable values MUST show '—', never '0'
  for (const bad of [
    null,
    undefined,
    Number.NaN,
    Infinity,
    -Infinity,
    '1.2',
    false,
  ]) {
    assert.equal(formatMetric('wing_sweep_r', bad), '—')
    assert.equal(formatMetric('post_catch_wing_response_r', bad), '—')
    assert.equal(formatMetric('ball_airborne_ratio', bad), '—')
  }
  // True numeric 0 still renders as 0 with unit
  assert.equal(formatMetric('max_simultaneous_airborne', 0), '0 球')
})

test('telemetry HTML omits PASS/FAIL, scores, and badges', () => {
  const html = telemetrySection({
    wing_sweep_r: 1.5,
    ball_airborne_ratio: 0.65,
    max_simultaneous_airborne: 2,
    mean_simultaneous_airborne: 1.4,
    velocity_smoothness_r_per_s: 0.22,
    post_catch_wing_response_r: null,
    wheel_radius_px: 120,
  })
  assert.ok(html.includes('1.50 R'))
  assert.ok(html.includes('65.0%'))
  assert.ok(html.includes('2 球'))
  assert.ok(html.includes('0.22 R/s'))
  assert.ok(html.includes('<dt>接球翼端响应</dt><dd>—</dd>'))
  assert.ok(html.includes('运动遥测'))
  assert.doesNotMatch(html, /评分|及格线|排名/)
  assert.doesNotMatch(html, /\b(PASS|FAIL|SCORE|GRADE|BADGE)\b/i)

  const summary = telemetrySummary({
    wing_sweep_r: 1.5,
    ball_airborne_ratio: 0.65,
    max_simultaneous_airborne: 2,
  })
  assert.equal(summary, '扫掠 1.50 R · 腾空 65.0% · 同空 2 球')
  assert.equal(telemetrySection(null), '')
  assert.equal(telemetrySummary(null), '')
  const fold = telemetryFold({ wing_sweep_r: 1.5, ball_airborne_ratio: 0.65 })
  assert.ok(fold.startsWith('<details class="drawer-fold telemetry-fold">'))
  assert.ok(!fold.includes(' open'))
  assert.ok(fold.includes('运动参数'))
  assert.ok(fold.includes('1.50 R'))
  assert.equal(telemetryFold(null), '')
})
