import { resolveRole, rowInRole } from './tiers.js'

// This view uses only the published ranked rows. A different effort is a
// different result even when plan, model and client are the same.
export const metrics = [
  ['ppm', '月产量', '只/月', 'calendar-days'],
  ['per_usd', '每美元产量', '只/美元', 'badge-dollar-sign'],
  ['pph', '每小时产量', '只/小时', 'timer'],
]

export const entryId = (r) => JSON.stringify([r.plan, ...r.group])
const normalize = (v) => v.toLowerCase().replace(/[\s._-]+/g, '')

export function queryMatcher(query) {
  const terms = query.trim().split(/\s+/).map(normalize)
  return (fields) => {
    const text = fields.map(normalize)
    return terms.every((term) => text.some((field) => field.includes(term)))
  }
}

export function rankingFilters(data, config = {}) {
  const { metric, model, client, query, effort, ceiling, best } = config ?? {}
  return {
    role: resolveRole(
      data.map((r) => r.group[0]),
      config?.role,
    ),
    metric: metrics.some(([id]) => id === metric) ? metric : 'ppm',
    ascending: config?.ascending === true,
    model: data.some((r) => r.group[0] === model) ? model : '',
    client: data.some((r) => r.group[1] === client) ? client : '',
    query: typeof query === 'string' ? query.slice(0, 100) : '',
    effort: data.some((r) => r.group[2] === effort) ? effort : '',
    ceiling: Number.isFinite(ceiling) && ceiling > 0 ? ceiling : null,
    best: best === true,
  }
}

export function rankRows(data, state) {
  const { metric, model, client, query, effort, ceiling, best, role } = state
  const matchesQuery = queryMatcher(query)
  const matches = data.filter((r) => {
    if (!rowInRole(r, role)) return false
    if (model && r.group[0] !== model) return false
    if (client && r.group[1] !== client) return false
    if (effort && r.group[2] !== effort) return false
    if (ceiling != null && r.usd > ceiling) return false
    return matchesQuery([r.plan_name, r.plan, ...r.group])
  })
  // A tied best stays visible. Retain the report order as the tie breaker
  // for display only, and give equal published values the same place.
  matches.sort((a, b) => b[metric] - a[metric])
  const leaders = new Map()
  const entries = best
    ? matches.filter((r) => {
        if (!leaders.has(r.plan)) leaders.set(r.plan, r[metric])
        return leaders.get(r.plan) === r[metric]
      })
    : matches
  const maximum = entries[0]?.[metric] || 0
  let place = 0
  const ranked = entries.map((row, i) => {
    if (!i || row[metric] !== entries[i - 1][metric]) place = i + 1
    return {
      row,
      place,
      share: maximum ? row[metric] / maximum : 0,
    }
  })
  // Change display order only, keeping tied rows in report order.
  if (state.ascending) ranked.sort((a, b) => b.place - a.place)
  return ranked
}

export function orderedEfforts(values) {
  const sequence = ['minimal', 'low', 'medium', 'high', 'xhigh', 'max']
  const weight = (value) => {
    const index = sequence.indexOf(value)
    return index === -1 ? sequence.length : index
  }
  return [...new Set(values)].sort((a, b) => weight(a) - weight(b))
}
