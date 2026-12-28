// A single non-login marker, independent of the public PR owner's identity.
export const credit = (author) => author === '匿名' ? author : '@' + author

export function authorCount(row) {
  if (row.anonymous_samples) {
    if (!row.authors) return '匿名'
    return row.authors + ' 人 + 匿名'
  }
  return row.authors + ' 人'
}
