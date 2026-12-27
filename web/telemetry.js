const escHtml = (v) =>
  String(v)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;')

export const TELEMETRY_FIELDS = [
  {
    key: 'wing_sweep_r',
    label: '翼端扫掠幅度',
    shortLabel: '扫掠',
    format: (v) => v.toFixed(2) + ' R',
  },
  {
    key: 'ball_airborne_ratio',
    label: '腾空占比',
    shortLabel: '腾空',
    format: (v) => (v * 100).toFixed(1) + '%',
  },
  {
    key: 'max_simultaneous_airborne',
    label: '最大同时腾空球数',
    shortLabel: '同空',
    format: (v) => Math.round(v) + ' 球',
  },
  {
    key: 'mean_simultaneous_airborne',
    label: '平均同时腾空球数',
    shortLabel: '均空',
    format: (v) => v.toFixed(2) + ' 球',
  },
  {
    key: 'velocity_smoothness_r_per_s',
    label: '非冲击速度平滑度',
    shortLabel: '平滑',
    format: (v) => v.toFixed(2) + ' R/s',
  },
  {
    key: 'post_catch_wing_response_r',
    label: '接球翼端响应',
    shortLabel: '接球响应',
    format: (v) => v.toFixed(2) + ' R',
  },
  {
    key: 'wheel_radius_px',
    label: '拟合轮径 R',
    shortLabel: '轮径',
    format: (v) => v.toFixed(1) + ' px',
  },
]

const FIELD_MAP = new Map(TELEMETRY_FIELDS.map((f) => [f.key, f]))

export function formatMetric(key, value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  const spec = FIELD_MAP.get(key)
  return spec ? spec.format(value) : String(value)
}

export function telemetrySummary(profile) {
  if (!profile || typeof profile !== 'object') return ''
  const keys = [
    'wing_sweep_r',
    'ball_airborne_ratio',
    'max_simultaneous_airborne',
  ]
  const parts = keys.map((k) => {
    const spec = FIELD_MAP.get(k)
    return spec.shortLabel + ' ' + formatMetric(k, profile[k])
  })
  return parts.join(' · ')
}

export function telemetrySection(profile) {
  if (!profile || typeof profile !== 'object') return ''
  const items = TELEMETRY_FIELDS.map(
    (f) =>
      `<div><dt>${escHtml(f.label)}</dt><dd>${escHtml(formatMetric(f.key, profile[f.key]))}</dd></div>`,
  ).join('')
  return `<section class="telemetry" aria-label="运动遥测">
  <div class="line"><strong>运动遥测</strong><small>纯客观物理观测，不设及格线、不打分、不排名</small></div>
  <dl>${items}</dl>
 </section>`
}
