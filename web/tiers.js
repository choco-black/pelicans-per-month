// Editorial grouping for the UI, reviewed against the providers' model guides.
// Never derive a role from price, effort, observed throughput or motion telemetry.
// Match full IDs so a new model cannot silently stand in for a main model.
const roles = new Map([
  ['gpt-6.3-astra', 'main'],
  ['gpt-6.2-sol', 'main'],
  ['gemini-4-carbon', 'main'],
  ['gemini-4-neon', 'main'],
  ['kimi-k3.1-pro', 'main'],
  ['minimax-m4', 'main'],
  ['glm-5.3', 'main'],
  ['hy4', 'main'],
  ['grok-4.6', 'main'],
  ['grok-4.7', 'main'],
  ['gpt-5.6-luna', 'fast'],
  ['gpt-6-luna', 'fast'],
  ['gemini-4-hydrogen', 'fast'],
  ['gemini-4-helium', 'fast'],
  ['kimi-k3.2-flash', 'fast'],
  ['minimax-m3.1-flash', 'fast'],
  ['deepseek-v4.1-flash', 'fast'],
  ['glm-5.3-flash', 'fast'],
  ['hy4-flash', 'fast'],
])

export const roleNames = {
  main: '主力模型',
  fast: '快速模型',
  unknown: '未分类',
  all: '全部混排',
}
export const modelRole = (id) => roles.get(id) ?? 'unknown'
export const roleName = (id) => roleNames[modelRole(id)]
export const inRole = (model, role) =>
  role === 'all' || modelRole(model) === role
export const rowInRole = (row, role) => inRole(row.group[0], role)

export function roleOptions(ids, allLabel = roleNames.all) {
  const present = new Set(ids.map(modelRole))
  return [
    ...['main', 'fast', 'unknown']
      .filter((r) => present.has(r))
      .map((r) => [r, roleNames[r]]),
    ['all', allLabel],
  ]
}

export function resolveRole(ids, requested) {
  if (['main', 'fast', 'unknown', 'all'].includes(requested)) return requested
  return ids.some((id) => modelRole(id) === 'main') ? 'main' : 'all'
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
