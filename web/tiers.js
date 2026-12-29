// Editorial grouping for the UI, reviewed against the providers' model guides.
// Never derive a role from price, effort, observed throughput or motion telemetry.
const roles = new Map([
  // Flagship / primary models
  ['claude-opus-5.6', 'flagship'],
  ['claude-opus-5.5', 'flagship'],
  ['claude-opus-5', 'flagship'],
  ['claude-opus-4.8', 'flagship'],
  ['claude-sonnet-5.6', 'flagship'],
  ['claude-sonnet-5.5', 'flagship'],
  ['claude-sonnet-5', 'flagship'],
  ['claude-fable-5.2', 'flagship'],
  ['claude-fable-5.1', 'flagship'],
  ['claude-fable-5', 'flagship'],
  ['gpt-6.3-astra', 'flagship'],
  ['gpt-6.2-sol', 'flagship'],
  ['gemini-4-neon', 'flagship'],
  ['gemini-4-carbon', 'flagship'],
  ['grok-4.7', 'flagship'],
  ['grok-4.6', 'flagship'],
  ['kimi-k3.1-pro', 'flagship'],
  ['glm-5.3', 'flagship'],
  ['glm-5.4', 'flagship'],
  ['minimax-m4', 'flagship'],
  ['hy4', 'flagship'],
  ['subq-savant-1.5', 'flagship'],
  ['qwen4-max', 'flagship'],
  ['step-5', 'flagship'],
  ['mimo-v2.6-pro', 'flagship'],
  // Fast / lightweight models
  ['gpt-6-luna', 'fast'],
  ['gpt-5.6-luna', 'fast'],
  ['gemini-4-helium', 'fast'],
  ['gemini-4-hydrogen', 'fast'],
  ['deepseek-v4.1-flash', 'fast'],
  ['glm-5.3-flash', 'fast'],
  ['hy4-flash', 'fast'],
  ['kimi-k3.2-flash', 'fast'],
  ['minimax-m3.1-flash', 'fast'],
  ['muse-ember-1.1', 'fast'],
  ['claude-haiku-5.5', 'fast'],
  ['mimo-v2.6-flash', 'fast'],
  ['qwen3.8-flash', 'fast'],
])

// Fast patterns are evaluated before flagship patterns so hybrids like
// "foo-pro-mini" or "claude-opus-mini" stay in fast rather than flagship.
const fastPatterns = [
  /(?:^|-)(?:flash|mini|lite|haiku|luna|helium|hydrogen|nano|fast)(?:$|-)/,
]
const flagshipPatterns = [
  /^claude-(?:opus|sonnet|fable)-/,
  /(?:^|-)(?:astra|sol|neon|carbon|pro|max)(?:$|-)/,
]

export const roleNames = {
  all: '全部',
  flagship: '旗舰主力',
  fast: '轻量快速',
  unknown: '未分类',
}

export function normalizeRole(requested) {
  if (requested === 'main') return 'flagship'
  if (['all', 'flagship', 'fast', 'unknown'].includes(requested))
    return requested
  return null
}

export function modelRole(id) {
  const key = String(id ?? '')
    .trim()
    .toLowerCase()
  if (!key) return 'unknown'
  const explicit = roles.get(key)
  if (explicit) return explicit
  if (fastPatterns.some((re) => re.test(key))) return 'fast'
  if (flagshipPatterns.some((re) => re.test(key))) return 'flagship'
  return 'unknown'
}

export const roleName = (id) => roleNames[modelRole(id)]
export const inRole = (model, role) => {
  const target = normalizeRole(role) ?? 'all'
  return target === 'all' || modelRole(model) === target
}
export const rowInRole = (row, role) => inRole(row.group[0], role)

export function roleOptions(ids, allLabel = roleNames.all) {
  const present = new Set(ids.map(modelRole))
  return [
    ['all', allLabel],
    ...['flagship', 'fast', 'unknown']
      .filter((r) => present.has(r))
      .map((r) => [r, roleNames[r]]),
  ]
}

export function resolveRole(_ids, requested) {
  return normalizeRole(requested) ?? 'all'
}

const missing = new Map([
  ['no subscription', '暂无匹配的订阅额度'],
  ['missing or ambiguous weights', '缺少明确的分项计费权重'],
  ['unverified plan weights', '套餐权重未通过校验'],
  ['unpriced cache writes', '缺少缓存写入费率'],
  ['no write rate', '缺少缓存写入费率'],
])

// Count distinct gallery works, never projections across plans. The report
// may contain works that passed all gates but lack usable price information.
export function coverage({
  galleryWorks,
  ranked,
  skipped = [],
  projections = [],
}) {
  const groups = new Map()
  for (const w of galleryWorks) {
    if (!groups.has(w.model)) groups.set(w.model, [])
    groups.get(w.model).push(w)
  }
  return [...groups]
    .map(([model, works]) => {
      const rows = ranked.filter((r) => r.group[0] === model)
      const plans = new Set(rows.map((r) => r.plan)).size
      const gaps = skipped.filter((r) => r.group[0] === model)
      const reasons = new Set(
        gaps
          .filter((r) => r.client_matched !== false)
          .map((r) => missing.get(r.reason))
          .filter(Boolean),
      )
      let reason
      if (plans) reason = plans + ' 个套餐可换算'
      else if (projections.some((r) => r.group[0] === model))
        reason = '仅有跨客户端估算'
      else if (reasons.size) reason = [...reasons].join('、')
      else if (gaps.length && gaps.every((r) => r.client_matched === false))
        reason = '暂无同客户端套餐'
      else if (works.every((w) => w.qualified === false))
        reason = '暂缺符合上榜条件的样本'
      else reason = '暂无同客户端的换算依据'
      return { model, works, plans, reason }
    })
    .sort((a, b) => b.plans - a.plans || a.model.localeCompare(b.model))
}
