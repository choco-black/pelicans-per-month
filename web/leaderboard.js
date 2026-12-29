import {
  $,
  drawer,
  esc,
  icon,
  label,
  opts,
  quantity,
  share,
  toast,
  usd,
  model,
} from './ui.js'
import { cents, sampleIndex } from './model.js'
import { authorCount } from './attribution.js'
import {
  BUDGET_PRESETS,
  basePlanName,
  entryId,
  filterOptions,
  metrics,
  queryMatcher,
  rankingFilters,
  rankRows,
  stateForRole,
} from './ranking.js'
import { roleTag, showRoles } from './model-guide.js'
import { boardRoleNames, inRole, roleName } from './tiers.js'

const name = (r) => label(r) + ' · ' + r.group[2]

function methodology(repo) {
  drawer(
    '统计口径',
    `<div class="guide">
    <dl>
      <dt>月产量</dt><dd>单份月额度 ÷ 单只加权消耗中位数，向下取整。含返工，不计限速。</dd>
      <dt>每美元产量</dt><dd>取整前月产量 ÷ 美元月费。</dd>
      <dt>每小时产量</dt><dd>3,600 秒 ÷ 单实例耗时中位数（秒）。</dd>
      <dt>排名与去重</dt><dd>当前筛选内产量最高为第一，同值并列。再次点击同一指标可切换升降序，名次不变。默认「合并同套餐档位与变体」按基础套餐 + 模型 + 客户端保留当前指标最优行（同值优先月付、标准/忙时），取消勾选可展开全部档位与计费/时段变体。共享额度不可叠加。</dd>
    </dl>
    <div class="row"><a href="${repo}/blob/main/docs/SPEC.md">完整计算规范 ↗</a><a href="report.json">数据 JSON</a></div>
  </div>`,
  )
}

function metricCell(id, entry) {
  const { row, share } = entry
  const number = quantity(row, id)
  const unit = metrics.find(([k]) => k === id)[2]
  return `<td class="main-value"><div class="measure"><span class="track" aria-hidden="true"><i style="width:${share * 100}%"></i></span>
     <b>${number}<small class="metric-unit"> ${unit}</small></b></div></td>`
}

function sideBySide(rows, { thumbnail, detail, openGallery, look }, compare) {
  const line = (title, content) =>
    `<tr><th scope="row">${title}</th>${rows.map((r) => '<td>' + content(r) + '</td>').join('')}</tr>`
  const measurements = metrics.map(([id, , unit]) => {
    const best = Math.max(...rows.map((r) => r[id]))
    return line(
      unit,
      (
        r,
      ) => `<b class="${r[id] === best ? 'winner' : ''}">${quantity(r, id)}</b>
      <span class="track"><i style="width:${best ? (r[id] / best) * 100 : 0}%"></i></span>`,
    )
  })
  drawer(
    '单份套餐对比',
    `<div class="side-by-side">
    <div class="scroll" tabindex="0" role="region" aria-label="所选组合对比">
      <table style="--plans: ${rows.length}">
        <thead><tr><th scope="col">套餐</th>${rows
          .map(
            (r, i) =>
              `<th scope="col"><button data-view="${i}">${thumbnail(r)}${esc(r.plan_name)}</button></th>`,
          )
          .join('')}</tr></thead>
        <tbody>
          ${line('模型定位', (r) => roleName(r.group[0]))}
          ${line('思考档', (r) => esc(r.group[2]))}
          ${line('模型', (r) => esc(model(r.group[0])))}
          ${line('客户端', (r) => esc(r.group[1]))}
          ${line('月费', (r) => usd(cents(r)))}
          ${measurements.join('')}
          ${line('样本', (r) => `${r.n} 份 / ${authorCount(r)}`)}
        </tbody>
      </table>
    </div>
    <div class="row"><button class="btn" id="pickGallery">${icon('images')} 查看作品</button>
      <button class="btn" id="pickArt" ${sampleIndex(rows).size < 2 ? 'hidden' : ''}>作品对照</button>
      <button class="btn primary" id="pickMatrix">自由比较 ${icon('arrow-up-right')}</button>
    </div></div>`,
  )
  for (const b of $('content').querySelectorAll('[data-view]'))
    b.onclick = () => detail(rows[b.dataset.view])
  $('pickGallery').onclick = () => openGallery(rows)
  $('pickArt').onclick = () => look('all', [...sampleIndex(rows).keys()])
  $('pickMatrix').onclick = () => {
    $('drawer').close()
    compare(rows.map((r) => ({ r, count: 1 })))
  }
}

export function leaderboard(data, links, compare, config) {
  const root = $('leaderboard')
  let state = rankingFilters(data, config)
  if (!data.some((r) => inRole(r.group[0], state.role))) state.role = 'all'
  const extraBudgets =
    state.ceiling != null && !BUDGET_PRESETS.includes(state.ceiling)
      ? [state.ceiling]
      : []
  const entries = new Map(data.map((r) => [entryId(r), r]))
  const selected = new Set(
    Array.isArray(config?.selected)
      ? config.selected.filter((id) => entries.has(id)).slice(0, 4)
      : [],
  )

  root.innerHTML = `<div class="rank-tools line">
    <div class="metric-tabs switch" role="group" aria-label="排行指标">
      ${metrics
        .map(
          ([id, title, , glyph]) =>
            `<button data-metric="${id}">${icon(glyph)}${title}</button>`,
        )
        .join('')}
    </div>
    <div class="rank-filters row">
      <label class="search">${icon('search')}<input id="searchRank" type="search" maxlength="100" aria-label="搜索套餐、模型或客户端" placeholder="搜索套餐、模型或客户端" value="${esc(state.query)}"></label>
      <button class="btn" id="shareRank" aria-label="分享当前榜单" title="分享当前榜单">${icon('share-2')}</button>
    </div>
  </div>
  <div class="rank-filter-bar" aria-label="快速筛选">
    <div class="filter-row-primary">
      <div id="roleTabs" class="filter-pills tier-pills" role="group" aria-label="切换榜单"></div>
      <div class="filter-selects">
        <select id="rankModel" aria-label="筛选模型"></select>
        <select id="rankClient" aria-label="筛选客户端"></select>
      </div>
    </div>
    <div class="filter-row-pills">
      <div class="pill-group">
        <span class="pill-label">思考档</span>
        <div id="effortPills" class="filter-pills" role="group" aria-label="按思考档筛选"></div>
      </div>
      <div class="pill-group">
        <span class="pill-label">月费</span>
        <div id="budgetPills" class="filter-pills" role="group" aria-label="按单份月费上限筛选"></div>
      </div>
    </div>
  </div>
  <div class="rank-context line">
    <div class="row context-left">
      <span id="rankCount" role="status"></span>
      <div id="activeChips" class="active-chips" hidden></div>
      <button id="clearRank" class="text-link" hidden>清除筛选</button>
    </div>
    <div class="row context-right">
      <label class="dedup-toggle"><input type="checkbox" id="dedupToggle" ${state.dedup ? 'checked' : ''}>合并同套餐档位与变体</label>
      <button class="text-link" id="listGallery">${icon('images')} <span></span></button>
      <button class="text-link" id="rolesHelp">${icon('layers')} 模型覆盖</button>
      <button class="text-link" id="look" ${links.models.length < 2 ? 'hidden' : ''}>${icon('git-compare-arrows')} 作品对照</button>
      <button class="text-link" id="aboutRank">${icon('circle-help')} 统计口径</button>
    </div>
  </div>
  <div class="rank-surface">
    <table class="results">
      <caption class="sr-only">单份 AI 订阅的产量排名，点击套餐查看详情</caption>
      <thead><tr>
        <th scope="col">名次</th><th scope="col" class="plan-col">套餐与模型</th>
        <th scope="col">思考档</th><th scope="col">月费</th>
        <th scope="col" id="activeMetricHead" data-column="${state.metric}"><button id="activeMetricSort" data-metric="${state.metric}"></button></th>
        <th scope="col">对比</th>
      </tr></thead>
      <tbody id="rankRows"></tbody>
    </table>
    <div id="rankEmpty" class="empty-state" hidden></div>
  </div>
  <div class="rank-end line"><button id="backTop">${icon('arrow-up')} 回到顶部</button></div>
  <aside id="picked" hidden aria-label="已选组合">
    <div class="row"><strong id="pickedCount" role="status"></strong><button id="clearPicked">清空</button></div>
    <button id="comparePicked" class="btn primary">${icon('git-compare-arrows')} 并排对比</button>
  </aside>`

  let result = []
  function rowHtml(entry, i) {
    const { row: r, place, variantCount, variantLabel } = entry
    const [id, client, effort] = r.group
    const groupedVariants = state.dedup && variantCount > 1
    const displayPlan = groupedVariants ? basePlanName(r) : r.plan_name
    const vLabel = groupedVariants ? variantLabel : ''
    const variantBadge = groupedVariants
      ? `<span class="variant-tag" title="当前展示「${esc(vLabel)}」变体，点击详情可切换全部 ${variantCount} 个计费/时段变体">${esc(vLabel)} · ${variantCount} 变体</span>`
      : ''
    return `<tr data-index="${i}">
      <td class="place"><span data-place="${place}">${place}</span></td>
      <th scope="row" class="plan-col"><button class="view-plan" aria-label="查看 ${esc(name(r))} 详情">
        ${links.thumbnail(r)}
        <span><strong>${esc(displayPlan)}</strong>${variantBadge}${state.role === 'all' ? roleTag(id) : ''}<small>${esc(model(id))} · ${esc(client)}</small></span>
      </button></th>
      <td class="effort"><span>${esc(effort)}</span></td>
      <td class="cost">${usd(cents(r))}<span class="compact-unit">/月</span></td>
      ${metricCell(state.metric, entry)}
      <td class="pick"><button aria-label="对比 ${esc(name(r))}" aria-pressed="${selected.has(entryId(r))}" title="加入或移出对比">${icon('plus')}${icon('check')}</button></td>
    </tr>`
  }

  function updatePicked() {
    $('picked').hidden = !selected.size
    $('comparePicked').disabled = selected.size < 2
    $('pickedCount').textContent = '已选 ' + selected.size + ' / 4 组'
    for (const b of $('rankRows').querySelectorAll('.pick button')) {
      const index = b.closest('tr').dataset.index
      b.setAttribute('aria-pressed', selected.has(entryId(result[index].row)))
    }
  }

  function focusActivePill(containerId) {
    const container = $(containerId)
    const active = container?.querySelector('[aria-pressed=true]')
    if (!active) return
    if (container.scrollWidth > container.clientWidth) {
      const left = active.offsetLeft - container.offsetLeft
      const right = left + active.offsetWidth
      if (left < container.scrollLeft) {
        container.scrollLeft = Math.max(0, left - 12)
      } else if (right > container.scrollLeft + container.clientWidth) {
        container.scrollLeft = right - container.clientWidth + 12
      }
    }
    active.focus({ preventScroll: true })
  }

  function renderFilterControls() {
    const available = filterOptions(data, state, { extraBudgets })

    $('roleTabs').innerHTML = available.roles
      .map(
        ({ id, label: text, count }) =>
          `<button type="button" class="pill" data-role="${id}" aria-pressed="${state.role === id}">${esc(text)}<span>${count}</span></button>`,
      )
      .join('')

    const modelList =
      state.model && !available.models.includes(state.model)
        ? [state.model, ...available.models].sort()
        : available.models
    $('rankModel').innerHTML = opts(
      [['', '全部模型'], ...modelList.map((id) => [id, model(id)])],
      state.model,
    )
    $('rankModel').value = state.model

    const clientList =
      state.client && !available.clients.includes(state.client)
        ? [state.client, ...available.clients].sort()
        : available.clients
    $('rankClient').innerHTML = opts(
      [['', '全部客户端'], ...clientList],
      state.client,
    )
    $('rankClient').value = state.client

    $('effortPills').innerHTML = [
      `<button type="button" class="pill" data-effort="" aria-pressed="${!state.effort}">全部档位</button>`,
      ...available.efforts.map(({ id, count }) => {
        const active = state.effort === id
        return `<button type="button" class="pill" data-effort="${esc(id)}" aria-pressed="${active}" ${!active && count === 0 ? 'disabled' : ''}>${esc(id)}</button>`
      }),
    ].join('')

    $('budgetPills').innerHTML = [
      `<button type="button" class="pill" data-budget="" aria-pressed="${state.ceiling == null}">月费不限</button>`,
      ...available.budgets.map(({ value, count }) => {
        const active = state.ceiling === value
        const labelText = '≤' + usd(Math.round(value * 100))
        return `<button type="button" class="pill" data-budget="${value}" aria-pressed="${active}" ${!active && count === 0 ? 'disabled' : ''}>${esc(labelText)}</button>`
      }),
    ].join('')

    const chips = []
    if (state.effort) chips.push(['effort', state.effort])
    if (state.ceiling != null)
      chips.push(['ceiling', '≤' + usd(Math.round(state.ceiling * 100))])
    if (state.model) chips.push(['model', model(state.model)])
    if (state.client) chips.push(['client', state.client])
    if (state.query.trim()) chips.push(['query', '“' + state.query.trim() + '”'])

    const chipsEl = $('activeChips')
    chipsEl.hidden = !chips.length
    chipsEl.innerHTML = chips
      .map(
        ([field, text]) =>
          `<button type="button" class="filter-chip" data-clear="${field}" aria-label="移除筛选 ${esc(text)}"><span>${esc(text)}</span>${icon('x')}</button>`,
      )
      .join('')
    $('clearRank').hidden = !(chips.length || !state.dedup)
    $('dedupToggle').checked = state.dedup
  }

  function render() {
    result = rankRows(data, state)
    renderFilterControls()
    const rows = result.map(({ row }) => row)
    const count = sampleIndex(rows).size
    const direction = state.ascending ? 'ascending' : 'descending'
    const activeMetric = metrics.find(([id]) => id === state.metric) || metrics[0]
    const [, activeTitle, activeUnit] = activeMetric
    const metricHead = $('activeMetricHead')
    metricHead.dataset.column = state.metric
    metricHead.setAttribute('aria-sort', direction)
    const metricBtn = $('activeMetricSort')
    metricBtn.dataset.metric = state.metric
    metricBtn.innerHTML = `${esc(activeTitle)} <span class="head-unit">(${esc(activeUnit)})</span> ${icon('arrow-down')}`
    for (const btn of root.querySelectorAll('[data-metric]')) {
      const active = state.metric === btn.dataset.metric
      btn.setAttribute('aria-pressed', active)
      btn.title = active && !state.ascending ? '点击升序排列' : '点击降序排列'
      btn.setAttribute('aria-label', btn.textContent.trim() + '，' + btn.title)
    }
    root.querySelector('.metric-tabs').dataset.direction = direction
    $('rankRows').innerHTML = result.map(rowHtml).join('')
    $('rankCount').textContent = rows.length + ' 组'
    $('listGallery').querySelector('span').textContent =
      '入榜样本（' + count + '）'
    $('listGallery').title = '查看 ' + count + ' 份入榜样本'
    $('listGallery').disabled = !count
    $('rankEmpty').hidden = !!rows.length
    root.querySelector('.results').hidden = !rows.length
    $('backTop').hidden = !rows.length
    if (!rows.length) {
      const hasAllMatches =
        state.role !== 'all' &&
        rankRows(data, stateForRole(data, state, 'all')).length > 0
      const match = queryMatcher(state.query)
      const unpriced = links.models.filter(
        (m) =>
          !m.plans &&
          inRole(m.model, state.role) &&
          state.query.trim() &&
          match([m.model]),
      )
      const hasAllUnpriced =
        state.role !== 'all' &&
        Boolean(state.query.trim()) &&
        links.models.some(
          (m) => !m.plans && !inRole(m.model, state.role) && match([m.model]),
        )
      const canSwitchToAll = hasAllMatches || hasAllUnpriced
      $('rankEmpty').innerHTML = data.length
        ? `<strong>${unpriced.length ? '已收录，暂无换算' : '无匹配组合'}</strong>
          ${
            unpriced.length
              ? unpriced
                  .map(
                    (m) =>
                      `<button class="unpriced" data-gallery="${esc(m.model)}">${esc(model(m.model))}
              <small>${esc(m.reason)}</small><b>查看 ${m.works.length} 幅作品</b></button>`,
                  )
                  .join('')
              : ''
          }
          <div class="row">
          ${canSwitchToAll ? `<button class="btn primary" data-role="all">切换到${boardRoleNames.all}</button>` : ''}
          ${!$('clearRank').hidden ? '<button class="btn" id="showAll">清除筛选</button>' : ''}
          <button id="emptyHelp" class="btn">查看模型覆盖</button></div>`
        : `<strong>暂无可换算套餐</strong><a class="btn" href="#gallery">作品图鉴</a>`
      if ($('showAll')) $('showAll').onclick = clear
      if ($('emptyHelp'))
        $('emptyHelp').onclick = () => showRoles(links, state.role)
    }
    updatePicked()
  }

  function clear() {
    const { role, metric, ascending } = state
    state = rankingFilters(data, { role, metric, ascending })
    $('searchRank').value = ''
    render()
    $('searchRank').focus()
  }

  // The section stays mounted across tabs. Replace handlers on a new shared view.
  root.onclick = (event) => {
    const unpriced = event.target.closest('[data-gallery]')
    if (unpriced) return links.showModel(unpriced.dataset.gallery)

    const clearChip = event.target.closest('[data-clear]')
    if (clearChip) {
      const field = clearChip.dataset.clear
      if (field === 'effort') state.effort = ''
      else if (field === 'ceiling') state.ceiling = null
      else if (field === 'model') state.model = ''
      else if (field === 'client') state.client = ''
      else if (field === 'query') {
        state.query = ''
        $('searchRank').value = ''
      }
      render()
      return
    }

    const tier = event.target.closest('[data-role]')
    if (tier) {
      state = stateForRole(data, state, tier.dataset.role)
      render()
      focusActivePill('roleTabs')
      return
    }

    const effortBtn = event.target.closest('[data-effort]')
    if (effortBtn) {
      const val = effortBtn.dataset.effort
      state.effort = val && state.effort === val ? '' : val
      render()
      focusActivePill('effortPills')
      return
    }

    const budgetBtn = event.target.closest('[data-budget]')
    if (budgetBtn) {
      const raw = budgetBtn.dataset.budget
      const val = raw ? Number(raw) : null
      state.ceiling = val != null && state.ceiling === val ? null : val
      render()
      focusActivePill('budgetPills')
      return
    }

    const sort = event.target.closest('[data-metric]')
    if (sort) {
      state.ascending = state.metric === sort.dataset.metric && !state.ascending
      state.metric = sort.dataset.metric
      render()
      return
    }

    const tr = event.target.closest('[data-index]')
    if (!tr) return
    const { row } = result[tr.dataset.index]
    if (!event.target.closest('.pick')) return links.detail(row)
    const id = entryId(row)
    if (selected.has(id)) selected.delete(id)
    else if (selected.size === 4)
      return toast('最多可对比 4 组，先移出一组再添加')
    else selected.add(id)
    updatePicked()
  }

  $('dedupToggle').onchange =
    $('rankModel').onchange =
    $('rankClient').onchange =
    $('searchRank').oninput =
      () => {
        state.query = $('searchRank').value
        state.model = $('rankModel').value
        state.client = $('rankClient').value
        state.dedup = $('dedupToggle').checked
        render()
      }

  $('shareRank').onclick = () =>
    share('rank', { ...state, selected: [...selected] })
  $('aboutRank').onclick = () => methodology(links.repo)
  $('rolesHelp').onclick = () => showRoles(links, state.role)
  $('look').onclick = () => links.look(state.role)
  $('listGallery').onclick = () =>
    links.openGallery(result.map(({ row }) => row))
  $('clearRank').onclick = clear
  $('backTop').onclick = () => {
    root.scrollIntoView()
    root
      .querySelector('.metric-tabs [aria-pressed=true]')
      .focus({ preventScroll: true })
  }
  $('clearPicked').onclick = () => {
    selected.clear()
    updatePicked()
  }
  $('comparePicked').onclick = () =>
    sideBySide(
      [...selected].map((id) => entries.get(id)),
      links,
      compare,
    )
  render()
}
