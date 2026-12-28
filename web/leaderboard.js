import {
  $,
  confidence,
  drawer,
  esc,
  icon,
  label,
  opts,
  quantity,
  share,
  toast,
  unique,
  usd,
  model,
} from './ui.js'
import { cents, sampleIndex } from './model.js'
import { authorCount } from './attribution.js'
import {
  entryId,
  metrics,
  orderedEfforts,
  queryMatcher,
  rankingFilters,
  rankRows,
} from './ranking.js'
import { describeRole, roleBar, roleTag, showRoles } from './model-guide.js'
import { inRole, modelRole, roleName, roleNames } from './tiers.js'

const guides = {
  ppm: '按一份套餐的月额度估算，横条越长，月产量越高。',
  per_usd: '月产量取整前除以月费，数值越高，同样的钱能画得越多。',
  pph: '按单个实例的耗时中位数换算。共用样本的套餐速度相同。',
}
const name = (r) => label(r) + ' · ' + r.group[2]

function methodology(repo) {
  drawer(
    '榜单怎么看？',
    `<div class="guide">
    <h3>每一行代表什么？</h3>
    <p>一个套餐搭配一种模型、客户端和思考档。不同思考档分别列出，同名档位不代表能力相同。同一份作品可以换算多个套餐，共用的额度不能相加。</p>
    <h3>三个指标分别回答什么问题？</h3>
    <dl>
      <dt>一份订阅每月能画几只？</dt><dd>月产量 = 单份月额度 ÷ 每只的典型消耗，向下取整。消耗按样本的加权 Token 用量取中位数，包含调试与返工。</dd>
      <dt>每花一美元能画几只？</dt><dd>每美元产量用取整前的月产量除以月费，保留三位小数。</dd>
      <dt>一小时能画几只？</dt><dd>每小时产量用 1 小时除以单只耗时的中位数。多买订阅只增加额度，不会加快单个实例的速度。</dd>
    </dl>
    <h3>名次和横条怎么读？</h3>
    <p>名次只在当前筛选结果内比较，数值相同则并列。横条从零开始，最长的一条对应当前最高值。「每套餐只看最高」保留该指标并列最高的所有组合。</p>
    <h3>为什么会标低置信度？</h3>
    <p>榜单只收录纯净环境、9 项验收全过、计量完整且有同客户端换算依据的样本。一份即可上榜，单个样本的结果可能波动很大。</p>
    <p>中档至少要有 5 份样本和 2 位作者，高档至少需要 10 份样本和 3 位作者。样本差异及上游额度、价格的可靠程度也会影响最终档位。</p>
    <p>月产量是额度估算，不计限速，也不衡量成功率或画风。纯娱乐，不构成购买建议。</p>
    <div class="row"><a href="${repo}/blob/main/SPEC.md">完整计算规范 ↗</a><a href="report.json">数据 JSON</a></div>
  </div>`,
  )
}

function badge(r) {
  return `<span class="evidence" data-level="${esc(r.confidence)}">${confidence(r.confidence)}</span>`
}

function metricCell(id, entry, active) {
  const { row, share } = entry
  const number = quantity(row, id)
  const unit = metrics.find(([k]) => k === id)[2]
  return active
    ? `<td class="main-value"><div class="measure"><span class="track" aria-hidden="true"><i style="width:${share * 100}%"></i></span>
       <b>${number}<small class="compact-unit"> ${unit}</small></b></div></td>`
    : `<td class="other-value"><span class="compact-unit">${unit} </span>${number}</td>`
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
  const mixed = unique(rows.map((r) => modelRole(r.group[0]))).length > 1
  drawer(
    '所选组合对比',
    `<div class="side-by-side">
    <p>每个套餐按一份计算。每行横条按该行最高值缩放。</p>
    ${mixed ? '<p class="projection">所选模型定位不同，产量高低不能说明作品质量。</p>' : ''}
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
          ${line('置信度', badge)}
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
  const roles = roleBar(data, links.models)
  if (!config?.role && links.models.some((m) => modelRole(m.model) === 'main'))
    state.role = 'main'
  const entries = new Map(data.map((r) => [entryId(r), r]))
  const selected = new Set(
    Array.isArray(config?.selected)
      ? config.selected.filter((id) => entries.has(id)).slice(0, 4)
      : [],
  )
  const efforts = orderedEfforts(data.map((r) => r.group[2]))
  const prices = unique([
    20,
    50,
    100,
    200,
    ...data.map((r) => Math.ceil(r.usd)),
    state.ceiling,
  ])
    .filter(
      (n) => n > 0 && (n === state.ceiling || data.some((r) => r.usd <= n)),
    )
    .sort((a, b) => a - b)
  root.innerHTML = `${roles}<div class="rank-tools line">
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
      <button class="btn" id="filterToggle" aria-expanded="${!!(state.effort || state.ceiling)}" aria-controls="filterOptions">${icon('sliders-horizontal')} 筛选</button>
      <div id="filterOptions">
        <select id="rankEffort" aria-label="筛选思考档">${opts([['', '全部思考档'], ...efforts], state.effort)}</select>
        <select id="rankPrice" aria-label="筛选单份月费上限">${opts([['', '月费不限'], ...prices.map((n) => [n, '月费 ≤ ' + usd(Math.round(n * 100))])], state.ceiling)}</select>
      </div>
      <button class="btn" id="shareRank" aria-label="分享当前榜单" title="分享当前榜单">${icon('share-2')}</button>
    </div>
  </div>
  <div class="rank-context line">
    <div class="row"><span id="rankCount" role="status"></span><button id="clearRank" class="text-link">清除筛选</button>
      <label><input type="checkbox" id="bestOnly" ${state.best ? 'checked' : ''}>每套餐只看最高</label></div>
    <div class="row"><button class="text-link" id="listGallery">${icon('images')} <span></span></button>
      <button class="text-link" id="aboutRank">${icon('circle-help')} 榜单说明</button></div>
  </div>
  <div class="rank-surface">
    <table class="results">
      <caption class="sr-only">单份 AI 订阅的产量排名，点击套餐查看详情</caption>
      <thead><tr>
        <th scope="col">名次</th><th scope="col" class="plan-col">套餐与模型</th>
        <th scope="col">思考档</th><th scope="col">月费</th>
        ${metrics.map(([id, , unit]) => `<th scope="col" data-column="${id}"><span class="compact-unit">${unit}</span><button data-metric="${id}">${unit} ${icon('arrow-down')}</button></th>`).join('')}
        <th scope="col">样本 / 作者</th><th scope="col">置信度</th><th scope="col">对比</th>
      </tr></thead>
      <tbody id="rankRows"></tbody>
    </table>
    <div id="rankEmpty" class="empty-state" hidden></div>
  </div>
  <div class="rank-end line"><span id="rankNote"></span><button id="backTop">${icon('arrow-up')} 回到榜首</button></div>
  <aside id="picked" hidden aria-label="已选组合">
    <div class="row"><strong id="pickedCount" role="status"></strong><button id="clearPicked">清空</button></div>
    <button id="comparePicked" class="btn primary">${icon('git-compare-arrows')} 并排对比</button>
  </aside>`

  let result = []
  function rowHtml(entry, i) {
    const { row: r, place } = entry
    const [id, client, effort] = r.group
    return `<tr data-index="${i}">
      <td class="place"><span data-place="${place}">${place}</span></td>
      <th scope="row" class="plan-col"><button class="view-plan" aria-label="查看 ${esc(name(r))} 详情">
        ${links.thumbnail(r)}
        <span><strong>${esc(r.plan_name)}</strong>${state.role === 'all' ? roleTag(id) : ''}<small>${esc(model(id))} · ${esc(client)}</small></span>
      </button></th>
      <td class="effort"><span>${esc(effort)}</span></td>
      <td class="cost">${usd(cents(r))}<span class="compact-unit">/月</span></td>
      ${metrics.map(([k]) => metricCell(k, entry, state.metric === k)).join('')}
      <td class="sample-count">${r.n} 份 <span>/</span> ${authorCount(r)}</td>
      <td class="confidence">${state.role === 'all' ? roleTag(id) : ''}<span class="compact-unit">置信度</span>${badge(r)}</td>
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
  function render() {
    result = rankRows(data, state)
    const rows = result.map(({ row }) => row)
    const count = sampleIndex(rows).size
    for (const btn of root.querySelectorAll('[data-metric]'))
      btn.setAttribute('aria-pressed', state.metric === btn.dataset.metric)
    for (const th of root.querySelectorAll('[data-column]')) {
      if (state.metric === th.dataset.column)
        th.setAttribute('aria-sort', 'descending')
      else th.removeAttribute('aria-sort')
    }
    $('rankRows').innerHTML = result.map(rowHtml).join('')
    $('rankCount').textContent = rows.length + ' 个组合'
    $('listGallery').querySelector('span').textContent =
      '入榜样本（' + count + '）'
    $('listGallery').title = '查看 ' + count + ' 份入榜样本'
    $('listGallery').disabled = !count
    $('clearRank').hidden = !(
      state.query ||
      state.effort ||
      state.ceiling ||
      state.best
    )
    $('filterToggle').classList.toggle(
      'filtered',
      !!(state.effort || state.ceiling),
    )
    $('rankEmpty').hidden = !!rows.length
    root.querySelector('.results').hidden = !rows.length
    $('backTop').hidden = !rows.length
    $('rankNote').textContent = rows.length ? guides[state.metric] : ''
    if (!rows.length) {
      const matches =
        state.role !== 'all' && rankRows(data, { ...state, role: 'all' })
      const alternative = matches?.length
        ? modelRole(matches[0].row.group[0])
        : null
      const match = queryMatcher(state.query)
      const unpriced = links.models.filter(
        (m) =>
          !m.plans &&
          inRole(m.model, state.role) &&
          state.query.trim() &&
          match([m.model]),
      )
      $('rankEmpty').innerHTML = data.length
        ? `<strong>${unpriced.length ? '已有达标作品，暂时无法估算月产量' : '当前分组没有匹配的组合'}</strong>
          ${
            unpriced.length
              ? unpriced
                  .map(
                    (m) =>
                      `<button class="unpriced" data-gallery="${esc(m.model)}">${esc(model(m.model))}
              <small>${esc(m.reason)}</small><b>查看 ${m.works.length} 幅作品</b></button>`,
                  )
                  .join('')
              : '<p>换个关键词、调整筛选条件，或查看其他分组。</p>'
          }
          <div class="row">
          ${alternative ? `<button class="btn primary" data-role="${alternative}">切换到${roleNames[alternative]}</button>` : ''}
          ${!$('clearRank').hidden ? '<button class="btn" id="showAll">清除筛选</button>' : ''}
          <button id="emptyHelp" class="btn">查看模型覆盖</button></div>`
        : `<strong>暂时没有可换算的套餐</strong><p>达标作品有完整计量和同客户端的换算依据后，就能在这里看到排名。</p><a class="btn" href="#gallery">查看作品图鉴</a>`
      if ($('showAll')) $('showAll').onclick = clear
      if ($('emptyHelp'))
        $('emptyHelp').onclick = () => showRoles(links, state.role)
    }
    updatePicked()
  }
  function clear() {
    state = rankingFilters(data, { metric: state.metric, role: state.role })
    $('searchRank').value = $('rankEffort').value = $('rankPrice').value = ''
    $('bestOnly').checked = false
    render()
    $('searchRank').focus()
  }
  // The section stays mounted across tabs. Replace handlers on a new shared view.
  root.onclick = (event) => {
    const unpriced = event.target.closest('[data-gallery]')
    if (unpriced) return links.showModel(unpriced.dataset.gallery)
    const tier = event.target.closest('[data-role]')
    if (tier) {
      state.role = tier.dataset.role
      describeRole(data, links.models, state.role)
      render()
      $('roleTabs').querySelector('[aria-pressed=true]').focus()
      return
    }
    const sort = event.target.closest('[data-metric]')
    if (sort) {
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
  $('bestOnly').onchange =
    $('rankEffort').onchange =
    $('rankPrice').onchange =
    $('searchRank').oninput =
      () => {
        state.query = $('searchRank').value
        state.effort = $('rankEffort').value
        state.ceiling = Number($('rankPrice').value) || null
        state.best = $('bestOnly').checked
        render()
      }
  $('filterToggle').onclick = (e) => {
    const b = e.currentTarget
    b.setAttribute('aria-expanded', b.getAttribute('aria-expanded') !== 'true')
  }
  $('shareRank').onclick = () =>
    share('rank', { ...state, selected: [...selected] })
  $('aboutRank').onclick = () => methodology(links.repo)
  $('rolesHelp').onclick = $('coverageTip').onclick = () =>
    showRoles(links, state.role)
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
  describeRole(data, links.models, state.role)
  render()
}
