import {
  $,
  esc,
  icon,
  fmt,
  unique,
  opts,
  drawer,
  share,
  toast,
  usd,
  model,
} from './ui.js'
import {
  resolve,
  findRow,
  quota,
  equivalent,
  cents,
  budgetCount,
  visibleIndices,
  comparisonData,
  key,
} from './model.js'
import { matrixLimits, savedMatrix } from './matrix-state.js'

import { orderedEfforts } from './ranking.js'
import {
  inRole,
  modelRole,
  normalizeRole,
  resolveRole,
  roleName,
  roleOptions,
  rowInRole,
} from './tiers.js'

const dimensions = ['model', 'client', 'effort']
const metrics = [
  ['ppm', 'PPM · 只 / 月'],
  ['per_usd', 'PPU · 只 / 美元'],
  ['pph', 'PPH · 只 / 小时'],
  ['relative', '相对首行'],
]
const clamp = (v, max = 100000) =>
  Math.max(0, Math.min(max, Math.trunc(Number(v) || 0)))
const storage = 'ppm.matrix.v1'
const action = (f, t, glyph, i = '', j = '') =>
  `<button data-f="${f}" data-i="${i}" data-j="${j}" aria-label="${esc(t)}" title="${esc(t)}">${glyph ? icon(glyph) : esc(t)}</button>`

export function matrix(
  ranked,
  { detail, thumbnail, openGallery },
  transfer,
  config,
  projections = [],
) {
  const root = $('compare')
  let enabled = false
  let editing = false
  let sortedColumn = -1
  let ascending = false
  const all = comparisonData(ranked, projections, true)
  const limits = matrixLimits(ranked, projections)
  let data = ranked
  if (!all.length) {
    root.textContent = '等待首份可换算的投稿。'
    return
  }
  const plans = unique(all.map((r) => r.plan))
  const plan = (p) => all.find((r) => r.plan === p)
  const fields = (group) =>
    Object.fromEntries(dimensions.map((k, i) => [k, group[i]]))
  const choices = dimensions.map((_, i) => unique(all.map((r) => r.group[i])))
  const roles = roleOptions(choices[0], '全部模型')
  const validFields = (v) =>
    Object.fromEntries(
      dimensions.map((k, i) => [k, choices[i].includes(v?.[k]) ? v[k] : '']),
    )
  function make(r, count = 1) {
    return {
      plan: r.plan,
      count,
      model: r.group[0],
      client: r.group[1],
      cells: [],
    }
  }
  function preset(source = data) {
    const rows = [...new Map(source.map((r) => [key(r), r])).values()].map(
      (r) => make(r),
    )
    const efforts = orderedEfforts(choices[2])
    return {
      rows,
      cols: efforts.slice(0, 20).map((e) => ({ name: e, effort: e })),
      role: resolveRole(source.map((r) => r.group[0])),
      metric: 'ppm',
      global: {},
      budget: 20000,
      mode: 'manual',
    }
  }
  // Shared URLs describe selections only. Never accept prices or computed results.
  function parse(v) {
    if (
      !Array.isArray(v?.cols) ||
      !Array.isArray(v.rows) ||
      !v.cols.length ||
      !v.rows.length
    )
      return
    const cols = v.cols.slice(0, 20).map((c, i) => ({
      ...validFields(c),
      name: String(c?.name || i + 1).slice(0, 40),
    }))
    const rows = v.rows
      .slice(0, limits.total)
      .filter((r) => plans.includes(r?.plan))
      .map((r) => ({
        ...validFields(r),
        plan: r.plan,
        count: Math.min(10000000, Math.max(0, Number(r.count) || 0)),
        cells: cols.map((_, j) => validFields(r.cells?.[j])),
      }))
    if (!rows.length) return
    const reqRole = normalizeRole(v.role)
    return {
      rows,
      cols,
      global: validFields(v.global),
      role: reqRole && roles.some(([id]) => id === reqRole) ? reqRole : 'all',
      budget: clamp(v.budget, 10000000),
      mode: ['whole', 'equal'].includes(v.mode) ? v.mode : 'manual',
      metric: metrics.some(([m]) => m === v.metric) ? v.metric : 'ppm',
    }
  }
  let s = parse(config) || preset()
  // Retain row identities, budgets and cell overrides when switching back.
  const hasNative = (row) =>
    ranked.some(
      (r) =>
        r.plan === row.plan &&
        (!row.model || row.model === r.group[0]) &&
        (!row.client || row.client === r.group[1]),
    )
  const isProjectionRow = (row) =>
    !hasNative(row) &&
    projections.some(
      (r) =>
        r.plan === row.plan &&
        (!row.model || row.model === r.group[0]) &&
        (!row.client || row.client === r.group[1]),
    )
  const group = (r, j) => resolve(s.global, r, s.cols[j], j)
  const matchesRole = (row) =>
    s.cols.some((_, j) => {
      const [id] = group(row, j)
      return !id || inRole(id, s.role)
    })
  const available = () =>
    visibleIndices(s.rows).filter((i) => {
      const row = s.rows[i]
      if (!matchesRole(row)) return false
      return (
        enabled ||
        (ranked.some((r) => r.plan === row.plan) && !isProjectionRow(row))
      )
    })
  function setScope(on) {
    enabled = on
    data = comparisonData(ranked, projections, on)
    if (on && !s.rows.some(isProjectionRow)) {
      const extra = preset(projections)
      for (const row of extra.rows) {
        if (s.rows.length >= limits.total) break
        if (
          !s.rows.some(
            (r) =>
              r.plan === row.plan &&
              r.model === row.model &&
              r.client === row.client,
          )
        )
          s.rows.push(row)
      }
      if (!s.cols.length) s.cols = extra.cols
      if (s.mode !== 'manual') applyBudget(s.mode)
    }
  }
  if (s.mode !== 'manual') applyBudget(s.mode)
  if (transfer?.length) {
    const efforts = unique(transfer.map(({ r }) => r.group[2]))
    const selectedRoles = unique(transfer.map(({ r }) => modelRole(r.group[0])))
    s.role = selectedRoles.length === 1 ? selectedRoles[0] : 'all'
    s.rows = transfer.map(({ r, count }) => ({
      ...make(r, count),
      effort: efforts.length === 1 ? '' : r.group[2],
    }))
    s.cols =
      efforts.length === 1
        ? [{ name: efforts[0], effort: efforts[0] }]
        : [{ name: '所选思考档' }]
  }
  const record = (r, j) => {
    const fields = group(r, j)
    return inRole(fields[0], s.role) ? findRow(data, r.plan, fields) : undefined
  }
  const money = (r) =>
    s.mode === 'equal' ? s.budget : Math.round(r.count * cents(plan(r.plan)))
  function applyBudget(mode) {
    s.mode = mode
    for (const r of s.rows) r.count = budgetCount(plan(r.plan), s.budget, mode)
  }
  function number(row, j) {
    const item = record(row, j)
    if (!item || !money(row)) return null
    if (['per_usd', 'pph'].includes(s.metric)) return item[s.metric]
    return s.mode === 'equal'
      ? equivalent(item, s.budget)
      : quota(item, row.count)
  }
  function cell(r, i, j, value, maximum) {
    const item = record(r, j)
    const ratio = maximum > 0 && value != null ? value / maximum : 0
    const title = group(r, j)
      .map((v) => v || '未指定')
      .join(' · ')
    const t =
      value == null
        ? !item
          ? !inRole(group(r, j)[0], s.role)
            ? '非当前分组'
            : '暂无换算'
          : '缺少基准'
        : s.metric === 'relative'
          ? value.toFixed(2) + '×'
          : fmt(value)
    const badge = item?.cross_client
      ? '<small class="projection">跨客户端估算 · ' +
        esc(item.group[1]) +
        '</small>'
      : ''
    const custom =
      item &&
      (item.group[0] !== r.model ||
        item.group[1] !== r.client ||
        !s.cols[j].effort ||
        item.group[2] !== s.cols[j].effort)
    const subtitle = custom
      ? item.group[0] === r.model && item.group[1] === r.client
        ? item.group[2]
        : title
      : ''
    return `<td style="--heat:${ratio * 0.19}">
      <button class="value" data-f="detail" data-i="${i}" data-j="${j}" title="${esc(title)}"
        aria-label="${esc(plan(r.plan).plan_name + ' ' + title + ' ' + t + (item?.cross_client ? ' 跨客户端估算' : ''))}">
        ${thumbnail(item)}<span>${value == null ? '<small>' + t + '</small>' : '<b>' + t + '</b>'}
        ${subtitle ? '<small>' + esc(subtitle) + '</small>' : ''}${badge}</span>
      </button>${editing ? action('cell', '配置单元格', 'settings-2', i, j) : ''}
    </td>`
  }
  function tools(axis, i) {
    return [
      ['edit', '设置', 'settings-2'],
      ['copy', '复制', 'copy'],
      ['prev', '前移', axis === 'row' ? 'arrow-up' : 'arrow-left'],
      ['next', '后移', axis === 'row' ? 'arrow-down' : 'arrow-right'],
      ['del', '删除', 'trash-2'],
    ]
      .map(([k, t, g]) => action(axis + k, t, g, i))
      .join('')
  }
  function render(keepControls = false) {
    const visible = available()
    if (!keepControls)
      root.innerHTML = `<div class="line page-title"><h1>自由比较</h1>
        <div class="row matrix-actions">
          ${action('reset', '恢复默认', 'rotate-ccw')}${action('save', '保存到本地', 'save')}
          ${action('load', '读取本地')}${action('share', '分享', 'share-2')}
        </div></div>
      <div class="line matrix-options">
        <select id="matrixRole" aria-label="比较模型定位">${opts(roles, s.role)}</select>
        <label class="cross-option"><input type="checkbox" id="crossClient" ${enabled ? 'checked' : ''}> 跨客户端估算</label>
      </div>
      <div class="panel">
        <div class="line controls">
          <div class="row"><label>统一预算 $ <input id="budget" type="number" required min="0.01" max="100000" step="0.01" value="${s.budget / 100}"></label>
            <div class="row presets">${[20, 50, 100, 200, 500].map((v) => action('preset', '$' + v, null, v)).join('')}</div>
          </div>
          <div class="switch" role="group" aria-label="数量设置">
            <button data-f="single">每款一份</button>
            <button data-f="whole">整份购买</button>
            <button data-f="equal">等价折算</button>
          </div>
        </div>
        <div id="matrixBody"></div>
      </div>`
    if (!data.length) {
      root.querySelector('.panel').innerHTML =
        '<p>暂无同客户端的可换算样本。</p>'
      return
    }
    const mode =
      s.mode === 'manual' && s.rows.every((r) => r.count === 1)
        ? 'single'
        : s.mode
    for (const k of ['whole', 'equal', 'single'])
      root
        .querySelector('[data-f="' + k + '"]')
        .setAttribute('aria-pressed', mode === k)
    for (const preset of root.querySelectorAll('[data-f="preset"]'))
      preset.setAttribute(
        'aria-pressed',
        s.mode !== 'manual' && s.budget === +preset.dataset.i * 100,
      )
    const values = visible.map((i) =>
      s.cols.map((_, j) => number(s.rows[i], j)),
    )
    if (s.metric === 'relative' && values.length) {
      const base = [...values[0]]
      for (const row of values)
        row.forEach(
          (v, j) => (row[j] = v != null && base[j] ? v / base[j] : null),
        )
    }
    const maxima = s.cols.map((_, j) =>
      Math.max(0, ...values.map((v) => v[j] ?? 0)),
    )
    const hidden = s.rows.filter(
      (r) => r.count < 1 && matchesRole(r) && (enabled || !isProjectionRow(r)),
    ).length
    $('matrixBody').innerHTML =
      `<div class="line matrix-bar"><div class="row"><select aria-label="指标" id="metric">${opts(metrics, s.metric)}</select><small>${visible.length} 组${hidden ? ' · 预算不足 ' + hidden + ' 组' : ''}</small></div>
        <div class="row">
          <button data-f="gallery">${icon('images')} 本表图鉴</button>
          ${editing ? action('global', '全局默认') + action('addrow', '＋ 套餐') + action('addcol', '＋ 比较列') : ''}
          <button class="btn" data-f="editing" aria-pressed="${editing}">${icon(editing ? 'check' : 'settings-2')} ${editing ? '完成编辑' : '编辑行列'}</button>
        </div>
      </div>
      <div class="scroll" tabindex="0" role="region" aria-label="套餐比较矩阵">
      <table class="matrix"><thead><tr><th scope="col">订阅套餐 / 总价</th>${s.cols
        .map(
          (c, j) =>
            `<th scope="col" ${sortedColumn === j ? `aria-sort="${ascending ? 'ascending' : 'descending'}"` : ''}>
          ${action('sort', c.name + (sortedColumn !== j ? ' ↕' : ascending ? ' ↑' : ' ↓'), null, j)}
          ${editing ? '<div class="tools">' + tools('col', j) + '</div>' : ''}
        </th>`,
        )
        .join('')}</tr></thead>
      <tbody>${visible
        .map((i, index) => {
          const r = s.rows[i]
          const p = plan(r.plan)
          const context = [r.model ? model(r.model) : '', r.client].filter(
            Boolean,
          )
          return `<tr><th scope="row"><strong>${esc(p.plan_name)}</strong>
          <small>${esc(context.join(' · '))}</small>
          ${s.role === 'all' && r.model ? `<small>${roleName(r.model)}</small>` : ''}
          <div class="quantity">
            ${usd(cents(p))} × ${
              s.mode === 'equal'
                ? fmt(s.budget / cents(p))
                : `<input aria-label="${esc(p.plan_name)} 数量" data-count="${i}" type="number" required min="1" step="any" max="10000000" value="${r.count}">`
            }
            ${action('match', usd(money(r)), null, i)}
          </div>
          ${editing ? '<div class="tools">' + tools('row', i) + '</div>' : ''}
        </th>${s.cols.map((_, j) => cell(r, i, j, values[index][j], maxima[j])).join('')}</tr>`
        })
        .join('')}</tbody></table></div>
      ${!enabled && s.rows.some(isProjectionRow) ? '<p>跨客户端估算已隐藏</p>' : ''}
      ${
        visible.length || (!enabled && s.rows.every(isProjectionRow))
          ? ''
          : hidden
            ? '<p role="status">预算不足一份</p>'
            : '<p role="status">当前分组无匹配套餐</p>'
      }
      <details class="matrix-notes"><summary>比较口径</summary>
      <p>列内独立着色。相对值以首个可见行为基准。配置优先级为单元格、列、行、全局。整份购买向下取整，等价折算允许小数份。共享额度不可叠加。</p></details>`
  }
  function edit(type, i, j) {
    const row = s.rows[i],
      col = s.cols[type === 'col' ? i : j]
    const v =
      type === 'cell'
        ? row.cells[j]
        : type === 'row'
          ? row
          : type === 'col'
            ? col
            : s.global
    const names = ['模型', '客户端', '思考档']
    const pool =
      type === 'cell' ? data.filter((r) => r.plan === row.plan) : data
    drawer(
      '配置' +
        { cell: '单元格', row: '套餐', col: '比较列', global: '全局默认' }[
          type
        ],
      (type === 'row'
        ? '<label>套餐<select id="plan">' +
          opts(
            unique(data.map((r) => r.plan)).map((k) => [k, plan(k).plan_name]),
            row.plan,
          ) +
          '</select></label>'
        : '') +
        (type === 'col'
          ? '<label>列名<input maxlength="40" id="name" value="' +
            esc(col.name) +
            '"></label>'
          : '') +
        dimensions
          .map(
            (k, n) =>
              '<label>' +
              names[n] +
              '<select id="dim' +
              n +
              '">' +
              opts(
                [
                  ['', '继承'],
                  ...unique(pool.map((r) => r.group[n])).map((x) => [
                    x,
                    n ? x : model(x),
                  ]),
                ],
                v?.[k],
              ) +
              '</select></label>',
          )
          .join('') +
        '<button id="apply" class="btn primary">应用</button>',
    )
    $('apply').onclick = () => {
      const f = fields(dimensions.map((_, n) => $('dim' + n).value))
      if (type === 'cell') row.cells[j] = f
      else Object.assign(v, f)
      if (type === 'row') {
        row.plan = $('plan').value
        if (s.mode !== 'manual') applyBudget(s.mode)
      }
      if (type === 'col') col.name = $('name').value.trim() || '自定义'
      $('drawer').close()
      refresh()
    }
  }
  function refresh(keepBudgetControls = false, sort = -1) {
    sortedColumn = sort
    const active = document.activeElement
    const actionKey = active?.dataset.f
    // A blur can precede a click on a budget preset. Keep that click target
    // attached while the matrix updates.
    const { scrollLeft = 0, scrollTop = 0 } =
      root.querySelector('.scroll') || {}
    render(keepBudgetControls)
    root.querySelector('.scroll')?.scrollTo(scrollLeft, scrollTop)
    if (actionKey && !active.isConnected) {
      const next = [...root.querySelectorAll('[data-f]')].find(
        (el) =>
          el.dataset.f === actionKey &&
          el.dataset.i === active.dataset.i &&
          el.dataset.j === active.dataset.j,
      )
      next?.focus({ preventScroll: true })
    } else if (active?.id && !active.isConnected)
      $(active.id)?.focus({ preventScroll: true })
  }
  root.onchange = (e) => {
    if (e.target.id === 'crossClient') {
      setScope(e.target.checked)
      refresh()
      return
    }
    if (e.target.id === 'matrixRole') s.role = e.target.value
    else if (e.target.id === 'metric') s.metric = e.target.value
    else if (e.target.id === 'budget') {
      if (!e.target.reportValidity()) return
      s.budget = clamp(Math.round(+e.target.value * 100), 10000000)
      applyBudget(s.mode === 'whole' ? 'whole' : 'equal')
    } else if (e.target.hasAttribute('data-count')) {
      if (!e.target.reportValidity()) return
      s.rows[e.target.dataset.count].count = e.target.valueAsNumber
      s.mode = 'manual'
    } else return
    refresh(e.target.id === 'budget')
  }
  root.onclick = (e) => {
    const button = e.target.closest('[data-f]')
    if (!button) return
    const { f, i: a, j: b } = button.dataset,
      i = Number(a),
      j = Number(b),
      r = s.rows[i]
    if (f === 'gallery') {
      const items = available()
        .flatMap((index) => s.cols.map((_, j) => record(s.rows[index], j)))
        .filter(Boolean)
      return items.length ? openGallery(items) : toast('当前没有匹配的上榜作品')
    }
    if (f === 'share') return share('compare', savedMatrix(s))
    if (f === 'save' || f === 'load') {
      try {
        if (f === 'save') {
          localStorage.setItem(storage, JSON.stringify(savedMatrix(s)))
          return toast('已保存在本机')
        }
        const saved = parse(JSON.parse(localStorage.getItem(storage)))
        if (!saved) return toast('没有可用的保存记录')
        s = saved
        if (s.mode !== 'manual') applyBudget(s.mode)
      } catch {
        return toast('本地存储不可用')
      }
    }
    if (f === 'detail') {
      const entry = record(r, j)
      return entry ? detail(entry) : edit('cell', i, j)
    }
    if (f === 'global' || f === 'cell') return edit(f, i, j)
    if (f === 'reset') {
      setScope(false)
      s = preset()
    }
    if (f === 'single') {
      s.mode = 'manual'
      s.rows.forEach((r) => (r.count = 1))
    }
    if (f === 'match' || f === 'preset') {
      s.budget = f === 'match' ? money(r) : i * 100
      applyBudget(s.mode === 'whole' ? 'whole' : 'equal')
    }
    if (f === 'whole' || f === 'equal') applyBudget(f)
    if (f === 'editing') editing = !editing
    if (f === 'sort') {
      ascending = sortedColumn === i && !ascending
      s.rows.sort((a, b) => {
        const left = number(a, i)
        const right = number(b, i)
        if (left == null || right == null)
          return Number(left == null) - Number(right == null)
        return ascending ? left - right : right - left
      })
      return refresh(false, i)
    }
    if (f === 'addrow' || f === 'addcol') {
      const row = f === 'addrow'
      if (row ? !canAddRow() : s.cols.length >= 20) return toast('已达矩阵上限')
      if (row) {
        const entry = data.find((item) => rowInRole(item, s.role))
        if (!entry) return toast('当前分组没有可添加的套餐')
        s.rows.push(make(entry))
      } else s.cols.push({ name: '自定义' })
      if (s.mode !== 'manual') applyBudget(s.mode)
      refresh()
      return edit(row ? 'row' : 'col', (row ? s.rows : s.cols).length - 1)
    }
    if (f.startsWith('row') || f.startsWith('col')) {
      const row = f.startsWith('row'),
        op = f.slice(3),
        list = row ? s.rows : s.cols
      if (op === 'edit') return edit(row ? 'row' : 'col', i)
      if (op === 'copy' && (row ? !canAddRow() : list.length >= 20))
        return toast('已达矩阵上限')
      if (row && (op === 'prev' || op === 'next')) {
        const visible = available()
        const to = visible[visible.indexOf(i) + (op === 'prev' ? -1 : 1)]
        if (to !== undefined) [list[i], list[to]] = [list[to], list[i]]
        return refresh()
      }
      const n = list.length
      function change(arr) {
        arr.length = n
        if (op === 'del' && n > 1) arr.splice(i, 1)
        if (op === 'copy') arr.splice(i + 1, 0, structuredClone(arr[i]))
        const to = i + (op === 'prev' ? -1 : 1)
        if (['prev', 'next'].includes(op) && to >= 0 && to < n)
          [arr[i], arr[to]] = [arr[to], arr[i]]
      }
      change(list)
      if (!row) s.rows.forEach((r) => change(r.cells))
    }
    refresh()
  }
  function canAddRow() {
    if (s.rows.length >= limits.total) return false
    return (
      enabled ||
      s.rows.filter((r) => !isProjectionRow(r)).length < limits.native
    )
  }
  render()
}
