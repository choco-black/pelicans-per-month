import { credit } from './attribution.js'

const USAGE_FIELDS = ['input', 'cache_read', 'cache_write', 'output']

function isValidWeights(weights) {
  return (
    Array.isArray(weights) &&
    weights.length === 4 &&
    weights.every((v) => typeof v === 'number' && Number.isFinite(v))
  )
}

function validDuration(sample) {
  const d = sample?.duration_ms
  return typeof d === 'number' && Number.isFinite(d) ? d : null
}

function floatCompare(a, b, scale = 1) {
  const tol = 1e-9 * Math.max(1, Math.abs(scale))
  const diff = a - b
  if (Math.abs(diff) <= tol) return 0
  return diff < 0 ? -1 : 1
}

function lexicalCompare(a, b) {
  const sa = String(a ?? '')
  const sb = String(b ?? '')
  if (sa === sb) return 0
  return sa < sb ? -1 : 1
}

export function sampleTimestamp(sampleId) {
  const match = String(sampleId ?? '').match(/(\d{8}T\d{6}Z)/)
  return match ? match[1] : ''
}

export function formatSampleTime(sampleId) {
  const ts = sampleTimestamp(sampleId)
  if (!ts) return ''
  return (
    ts.slice(0, 4) +
    '-' +
    ts.slice(4, 6) +
    '-' +
    ts.slice(6, 8) +
    ' ' +
    ts.slice(9, 11) +
    ':' +
    ts.slice(11, 13) +
    ' UTC'
  )
}

export function compareSampleAsc(a, b) {
  const ta = sampleTimestamp(a?.sample)
  const tb = sampleTimestamp(b?.sample)
  if (ta !== tb) return ta < tb ? -1 : 1
  return lexicalCompare(a?.sample, b?.sample)
}

export function compareSampleDesc(a, b) {
  return -compareSampleAsc(a, b)
}

export function medianValue(values) {
  if (!Array.isArray(values) || !values.length) return null
  const sorted = [...values].sort((a, b) => a - b)
  const mid = Math.floor(sorted.length / 2)
  return sorted.length % 2 === 1
    ? sorted[mid]
    : (sorted[mid - 1] + sorted[mid]) / 2
}

export function weightedCost(sample, weights) {
  if (!sample?.usage || !isValidWeights(weights)) return null
  let total = 0
  for (let i = 0; i < USAGE_FIELDS.length; i++) {
    const tokens = sample.usage[USAGE_FIELDS[i]]
    if (typeof tokens !== 'number' || !Number.isFinite(tokens)) return null
    total += tokens * weights[i]
  }
  return Number.isFinite(total) ? total : null
}

function compareByDuration(a, b, medianDuration) {
  const aHas = a.duration != null
  const bHas = b.duration != null
  if (aHas !== bHas) return aHas ? -1 : 1
  if (aHas && bHas && medianDuration != null) {
    const distCmp = floatCompare(
      Math.abs(a.duration - medianDuration),
      Math.abs(b.duration - medianDuration),
      medianDuration,
    )
    if (distCmp !== 0) return distCmp
    const durCmp = floatCompare(a.duration, b.duration, medianDuration)
    if (durCmp !== 0) return durCmp
  }
  return lexicalCompare(a.sample?.sample, b.sample?.sample)
}

// Pick the index of the median representative sample for a group.
// - With weights: sample minimizing |weightedCost - medianCost|, tie-breaking
//   by closeness to median duration_ms, then smaller duration_ms, then lexical sample ID.
// - Without weights (or if usage is missing on all samples): sample minimizing
//   |duration_ms - medianDuration|, tie-breaking by smaller duration_ms, then lexical sample ID;
//   if all durations are missing, falls back to the latest sample ID.
export function pickMedianIndex(samples, weights = null) {
  if (!Array.isArray(samples) || !samples.length) return -1
  if (samples.length === 1) return 0

  const entries = samples.map((sample, index) => ({
    index,
    sample,
    cost: isValidWeights(weights) ? weightedCost(sample, weights) : null,
    duration: validDuration(sample),
  }))

  const costCandidates = entries.filter((e) => e.cost != null)
  if (costCandidates.length) {
    const medCost = medianValue(costCandidates.map((e) => e.cost))
    const medDur = medianValue(
      costCandidates.map((e) => e.duration).filter((d) => d != null),
    )
    costCandidates.sort((a, b) => {
      const costCmp = floatCompare(
        Math.abs(a.cost - medCost),
        Math.abs(b.cost - medCost),
        medCost,
      )
      if (costCmp !== 0) return costCmp
      return compareByDuration(a, b, medDur)
    })
    return costCandidates[0].index
  }

  const durCandidates = entries.filter((e) => e.duration != null)
  if (durCandidates.length) {
    const medDur = medianValue(durCandidates.map((e) => e.duration))
    durCandidates.sort((a, b) => compareByDuration(a, b, medDur))
    return durCandidates[0].index
  }

  entries.sort((a, b) => compareSampleDesc(a.sample, b.sample))
  return entries[0].index
}

export function pickMedianSample(samples, weights = null) {
  const index = pickMedianIndex(samples, weights)
  return index >= 0 ? samples[index] : null
}

export function galleryGroupKey(work) {
  return JSON.stringify([
    work?.model ?? '',
    work?.harness ?? '',
    work?.effort ?? '',
  ])
}

// Collapse passing gallery works sharing (model, harness, effort) into one
// group card while preserving the order of first appearance (typically newest
// activity first). Within each group, samples are ordered chronologically and
// represented by their unweighted median sample.
export function groupGalleryWorks(works) {
  if (!Array.isArray(works) || !works.length) return []
  const buckets = new Map()
  for (const w of works) {
    const key = galleryGroupKey(w)
    if (!buckets.has(key)) buckets.set(key, [])
    buckets.get(key).push(w)
  }
  const groups = []
  for (const [key, items] of buckets.entries()) {
    const samples = [...items].sort(compareSampleAsc)
    const medianIndex = pickMedianIndex(samples)
    const representative = samples[medianIndex]
    const first = samples[0]
    groups.push({
      key,
      model: first.model,
      harness: first.harness,
      effort: first.effort,
      samples,
      representative,
      medianIndex,
      count: samples.length,
    })
  }
  return groups
}

export function groupAuthorsLabel(samples) {
  const named = new Set()
  let anon = 0
  for (const s of samples || []) {
    if (!s?.author || s.author === '匿名') anon++
    else named.add(s.author)
  }
  if (!named.size) return '匿名'
  if (named.size === 1 && !anon) return credit([...named][0])
  if (!anon) return `${named.size} 位作者`
  return `${named.size} 位作者 + 匿名`
}

export function samplePillTitle(sample, isMedian = false) {
  const parts = []
  const dur = validDuration(sample)
  parts.push(dur != null ? `${(dur / 1000).toFixed(1)} 秒` : '耗时未知')
  const time = formatSampleTime(sample?.sample)
  if (time) parts.push(time)
  if (sample?.author) parts.push(credit(sample.author))
  if (isMedian) parts.push('中位数代表')
  return parts.join(' · ')
}
