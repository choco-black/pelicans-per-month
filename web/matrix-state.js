import { key } from './model.js'

// Automatic catalog rows never draw from the 40-row customization budget.
// Keep the same limit for saved configurations and new comparisons.
export function matrixLimits(ranked, projections) {
  const ids = new Set(ranked.map(key))
  const native = ids.size + 40
  for (const row of projections) ids.add(key(row))
  return { native, total: ids.size + 40 }
}

export function savedMatrix(state) {
  // Avoid serializing a dense grid of inherited settings after reloading a link.
  const sparse = (cell) => {
    if (!cell) return null
    const { model, client, effort } = cell
    return model || client || effort ? cell : null
  }
  const rows = state.rows.map(({ cells, ...row }) => {
    const overrides = cells.map(sparse)
    while (overrides.length && !overrides.at(-1)) overrides.pop()
    return overrides.length ? { ...row, cells: overrides } : row
  })
  return { ...state, rows }
}
