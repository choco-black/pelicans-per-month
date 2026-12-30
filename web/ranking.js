import {
  boardRoleOptions,
  inRole,
  resolveBoardRole,
  rowInRole,
} from './tiers.js'

// This view uses only the published ranked rows. A different effort is a
// different result even when plan, model and client are the same.
export const metrics = [
  ['ppm', '月产量', '只/月', 'calendar-days'],
  ['per_usd', '每美元产量', '只/美元', 'badge-dollar-sign'],
  ['pph', '每小时产量', '只/小时', 'timer'],
]

export const BUDGET_PRESETS = [20, 50, 100, 200]

export const entryId = (r) => JSON.stringify([r.plan, ...r.group])

export function basePlanId(planId) {
  let id = String(planId ?? '')
  for (;;) {
    const next = id.replace(/(?:_annual|_offpeak|_peak|_day|_night)$/, '')
    if (next === id) break
    id = next
  }
  return id
}

export function planVariantMeta(row) {
  const id = String(row?.plan ?? '')
  const name = String(row?.plan_name ?? '')
  const isAnnual =
    /(?:^|_)annual(?:$|_)/.test(id) ||
    /\bAnnual\b/i.test(name) ||
    /年付/.test(name)
  const isOffpeak = /(?:^|_)offpeak(?:$|_)/.test(id) || /闲时/.test(name)
  const isPeak =
    !isOffpeak && (/(?:^|_)peak(?:$|_)/.test(id) || /忙时/.test(name))
  const isNight =
    !isOffpeak && !isPeak && (/(?:^|_)night(?:$|_)/.test(id) || /夜间/.test(name))
  const isDay =
    !isOffpeak && !isPeak && !isNight && (/(?:^|_)day(?:$|_)/.test(id) || /日间/.test(name))
  const period = isOffpeak
    ? 'offpeak'
    : isPeak
      ? 'peak'
      : isNight
        ? 'night'
        : isDay
          ? 'day'
          : null
  return { isAnnual, period }
}

export function basePlanName(row) {
  const cleaned = String(row?.plan_name ?? '')
    .replace(/\(\s*Annual\s*\)/gi, '')
    .replace(/\s+Annual\b/gi, '')
    .replace(/\s*年付/g, '')
    .replace(/\s*(?:闲时|忙时|日间|夜间(?:\s*0\.8×)?)\s*$/g, '')
    .replace(/\(\s*\)/g, '')
    .replace(/\s{2,}/g, ' ')
    .trim()
  return cleaned || String(row?.plan_name ?? '')
}

export function planVariantLabel(row, { includeMonthly = false } = {}) {
  const { isAnnual, period } = planVariantMeta(row)
  const parts = []
  if (isAnnual) parts.push('年付')
  else if (includeMonthly) parts.push('月付')
  if (period === 'peak') parts.push('忙时')
  else if (period === 'offpeak') parts.push('闲时')
  else if (period === 'day') parts.push('日间')
  else if (period === 'night') parts.push('夜间')
  return parts.join(' ')
}

function variantPriority(row) {
  const { isAnnual, period } = planVariantMeta(row)
  // On exact metric tie: non-annual (月付) before annual (年付),
  // then standard (0) before peak/day (1) before offpeak/night (2).
  const periodRank =
    period === 'offpeak' || period === 'night'
      ? 2
      : period === 'peak' || period === 'day'
        ? 1
        : 0
  return (isAnnual ? 10 : 0) + periodRank
}

export function variantSwitcherLabel(row, siblings = []) {
  const hasAnnual = siblings.some((v) => planVariantMeta(v).isAnnual)
  const hasPeriod = siblings.some((v) => planVariantMeta(v).period != null)
  const { isAnnual, period } = planVariantMeta(row)
  const parts = []
  if (hasAnnual) parts.push(isAnnual ? '年付' : '月付')
  if (hasPeriod) {
    parts.push(
      period === 'peak'
        ? '忙时'
        : period === 'offpeak'
          ? '闲时'
          : period === 'day'
            ? '日间'
            : period === 'night'
              ? '夜间'
              : '标准',
    )
  }
  return parts.join(' ') || row.plan_name
}

export function planVariantsFor(data, row) {
  if (!row || !Array.isArray(data)) return row ? [row] : []
  const base = basePlanId(row.plan)
  const [m, client, effort] = row.group
  const byPlan = new Map()
  for (const item of data) {
    if (
      basePlanId(item.plan) === base &&
      item.group[0] === m &&
      item.group[1] === client &&
      item.group[2] === effort
    ) {
      if (!byPlan.has(item.plan)) byPlan.set(item.plan, item)
    }
  }
  if (!byPlan.has(row.plan)) byPlan.set(row.plan, row)
  return [...byPlan.values()].sort(
    (a, b) =>
      variantPriority(a) - variantPriority(b) ||
      String(a.plan).localeCompare(String(b.plan)),
  )
}

export const dedupKey = (r) =>
  JSON.stringify([basePlanId(r.plan), r.group[0], r.group[1]])
const normalize = (v) => v.toLowerCase().replace(/[\s._-]+/g, '')

export function queryMatcher(query) {
  const terms = query.trim().split(/\s+/).filter(Boolean).map(normalize)
  if (!terms.length) return () => true
  return (fields) => {
    const text = fields.map(normalize)
    return terms.every((term) => text.some((field) => field.includes(term)))
  }
}

export function parseTabHash(rawHash = '') {
  const trimmed = String(rawHash ?? '').replace(/^#/, '')
  const eq = trimmed.indexOf('=')
  const q = trimmed.indexOf('?')
  if (q !== -1 && (eq === -1 || q < eq)) {
    return {
      id: trimmed.slice(0, q),
      payload: '',
      query: trimmed.slice(q + 1),
    }
  }
  if (eq !== -1) {
    return {
      id: trimmed.slice(0, eq),
      payload: trimmed.slice(eq + 1),
      query: '',
    }
  }
  return { id: trimmed, payload: '', query: '' }
}

export function mergeRankUrlRole(
  config,
  { hashQuery = '', search = '', initialLoad = false } = {},
) {
  const hashRole = new URLSearchParams(hashQuery).get('role')
  const searchRole = new URLSearchParams(search).get('role')
  const urlRole = hashRole ?? (initialLoad ? searchRole : null)
  if (config && typeof config === 'object' && !Array.isArray(config)) {
    if (config.role !== undefined || urlRole === null) return config
    return { ...config, role: urlRole }
  }
  return urlRole !== null ? { role: urlRole } : config
}

export function rankingFilters(data, config = {}) {
  const { metric, model, client, query, effort, ceiling, dedup, best } =
    config ?? {}
  // Default dedup is true (best effort + billing/time variant per base plan+model+client).
  // Preserve shared URLs with explicit dedup or legacy boolean best (including best: false).
  let resolvedDedup = true
  if (typeof dedup === 'boolean') resolvedDedup = dedup
  else if (typeof best === 'boolean') resolvedDedup = best
  const resolvedModel = data.some((r) => r.group[0] === model) ? model : ''
  const resolvedClient = data.some((r) => r.group[1] === client) ? client : ''
  let role = resolveBoardRole(
    data.map((r) => r.group[0]),
    config?.role,
  )
  // Preserve shared links targeting a model/client moved out of 主力榜 by
  // falling back to 全榜 so restored state and active tab counts always match.
  if (
    role !== 'all' &&
    ((resolvedModel && !inRole(resolvedModel, role)) ||
      (resolvedClient &&
        !data.some(
          (r) => inRole(r.group[0], role) && r.group[1] === resolvedClient,
        )))
  ) {
    role = 'all'
  }
  return {
    role,
    metric: metrics.some(([id]) => id === metric) ? metric : 'ppm',
    ascending: config?.ascending === true,
    model: resolvedModel,
    client: resolvedClient,
    query: typeof query === 'string' ? query.slice(0, 100) : '',
    effort: data.some((r) => r.group[2] === effort) ? effort : '',
    ceiling: Number.isFinite(ceiling) && ceiling > 0 ? ceiling : null,
    dedup: resolvedDedup,
  }
}

export function matchesFilters(row, state, { omit = null, matcher = null } = {}) {
  const { model, client, query, effort, ceiling, role } = state
  if (omit !== 'role' && !rowInRole(row, role)) return false
  if (omit !== 'model' && model && row.group[0] !== model) return false
  if (omit !== 'client' && client && row.group[1] !== client) return false
  if (omit !== 'effort' && effort && row.group[2] !== effort) return false
  if (omit !== 'ceiling' && ceiling != null && row.usd > ceiling) return false
  if (omit === 'query') return true
  const matchesQuery = matcher || queryMatcher(query || '')
  return matchesQuery([row.plan_name, row.plan, ...row.group])
}

export function stateForRole(data, state, nextRole) {
  const role = resolveBoardRole(
    data.map((r) => r.group[0]),
    nextRole,
  )
  const model = state.model && !inRole(state.model, role) ? '' : state.model
  const client =
    state.client &&
    !data.some((r) => inRole(r.group[0], role) && r.group[1] === state.client)
      ? ''
      : state.client
  return { ...state, role, model, client }
}

function collapsedVariantLabel(winner, bucketVariants) {
  if (bucketVariants.length <= 1) return ''
  const explicit = planVariantLabel(winner)
  if (explicit) return explicit
  const hasAnnual = bucketVariants.some((v) => planVariantMeta(v).isAnnual)
  const hasPeriod = bucketVariants.some((v) => planVariantMeta(v).period != null)
  if (hasPeriod && !hasAnnual) return '标准'
  return '月付'
}

export function isStandardPlanVariant(row) {
  const { isAnnual, period } = planVariantMeta(row)
  return !isAnnual && period !== 'offpeak' && period !== 'night'
}

function queryMentionsSpecialVariant(query) {
  return /(?:年付|annual|夜间|night|闲时|offpeak)/i.test(String(query ?? ''))
}

function variantGroupKey(r) {
  return JSON.stringify([basePlanId(r.plan), ...r.group])
}

function leaderboardPool(data, state) {
  if (state.dedup === false || queryMentionsSpecialVariant(state.query)) {
    return data
  }
  const hasStandard = new Set()
  for (const r of data) {
    if (isStandardPlanVariant(r)) hasStandard.add(variantGroupKey(r))
  }
  return data.filter(
    (r) => isStandardPlanVariant(r) || !hasStandard.has(variantGroupKey(r)),
  )
}

export function rankRows(data, state) {
  const { metric, query, dedup } = state
  const matcher = queryMatcher(query || '')
  const pool = leaderboardPool(data, state)
  const matches = pool.filter((r) => matchesFilters(r, state, { matcher }))
  // Keep original report order index as final deterministic tie-breaker.
  const indexed = matches.map((row, order) => ({ row, order }))
  let entries
  if (dedup !== false) {
    const groups = new Map()
    for (const item of indexed) {
      const k = dedupKey(item.row)
      if (!groups.has(k)) groups.set(k, [])
      groups.get(k).push(item)
    }
    const winners = []
    for (const bucket of groups.values()) {
      bucket.sort(
        (a, b) =>
          b.row[metric] - a.row[metric] ||
          variantPriority(a.row) - variantPriority(b.row) ||
          a.order - b.order,
      )
      const winner = bucket[0].row
      // Count sibling variants against full data so the table badge always
      // matches the variant switcher shown in the detail drawer.
      const fullVariants = planVariantsFor(data, winner)
      winners.push({
        row: winner,
        order: bucket[0].order,
        variantCount: fullVariants.length,
        variantLabel: collapsedVariantLabel(winner, fullVariants),
      })
    }
    winners.sort(
      (a, b) => b.row[metric] - a.row[metric] || a.order - b.order,
    )
    entries = winners
  } else {
    indexed.sort(
      (a, b) => b.row[metric] - a.row[metric] || a.order - b.order,
    )
    entries = indexed.map(({ row }) => ({
      row,
      variantCount: 1,
      variantLabel: '',
    }))
  }
  const maximum = entries[0]?.row[metric] || 0
  let place = 0
  const ranked = entries.map(({ row, variantCount, variantLabel }, i) => {
    if (!i || row[metric] !== entries[i - 1].row[metric]) place = i + 1
    return {
      row,
      place,
      share: maximum ? row[metric] / maximum : 0,
      variantCount,
      variantLabel,
    }
  })
  // Change display order only, keeping tied rows in report order.
  if (state.ascending) ranked.sort((a, b) => b.place - a.place)
  return ranked
}

export function orderedEfforts(values) {
  const sequence = ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max']
  const weight = (value) => {
    const index = sequence.indexOf(value)
    return index === -1 ? sequence.length : index
  }
  return [...new Set(values)].sort((a, b) => weight(a) - weight(b))
}

// Compute dynamically cross-linked filter options so model/client dropdowns
// never expose dead choices and tier/effort/budget pills show live counts.
export function filterOptions(data, state, { extraBudgets = [] } = {}) {
  const matcher = queryMatcher(state.query || '')
  const pool = leaderboardPool(data, state)
  const roleList = boardRoleOptions(pool.map((r) => r.group[0]))
  const roles = roleList.map(([id, label]) => ({
    id,
    label,
    count: rankRows(data, stateForRole(data, state, id)).length,
  }))

  const effortPool = pool.filter((r) =>
    matchesFilters(r, state, { omit: 'effort', matcher }),
  )
  const effortCounts = new Map()
  for (const r of effortPool) {
    const e = r.group[2]
    effortCounts.set(e, (effortCounts.get(e) || 0) + 1)
  }
  const allEfforts = orderedEfforts(pool.map((r) => r.group[2]))
  const efforts = allEfforts.map((id) => ({
    id,
    count: effortCounts.get(id) || 0,
  }))

  const budgetPool = pool.filter((r) =>
    matchesFilters(r, state, { omit: 'ceiling', matcher }),
  )
  const presetValues = BUDGET_PRESETS.filter((n) =>
    pool.some((r) => r.usd <= n),
  )
  for (const extra of [...extraBudgets, state.ceiling]) {
    if (
      Number.isFinite(extra) &&
      extra > 0 &&
      !presetValues.includes(extra)
    ) {
      presetValues.push(extra)
    }
  }
  presetValues.sort((a, b) => a - b)
  const budgets = presetValues.map((value) => ({
    value,
    count: budgetPool.filter((r) => r.usd <= value).length,
  }))

  const modelPool = pool.filter((r) =>
    matchesFilters(r, state, { omit: 'model', matcher }),
  )
  const models = [...new Set(modelPool.map((r) => r.group[0]))].sort()

  const clientPool = pool.filter((r) =>
    matchesFilters(r, state, { omit: 'client', matcher }),
  )
  const clients = [...new Set(clientPool.map((r) => r.group[1]))].sort()

  return { roles, efforts, budgets, models, clients }
}
