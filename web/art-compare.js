import { $, esc, drawer, icon, model, opts, unique, toast } from './ui.js'
import { preview, isPaused } from './cover.js'
import { inRole, roleName, roleOptions } from './tiers.js'
import { orderedEfforts } from './ranking.js'
import { credit } from './attribution.js'

const frames = [0, 0.5, 1.25, 2.25, 3.5, 4.75]

// Work only with the gallery partition. A missing price should never prevent
// a visual comparison and a sample used by three plans should appear once.
export function compareArt(works, open, initialRole, selected) {
  const byId = new Map(works.map((s) => [s.sample, s]))
  const source = selected
    ? selected.map((id) => byId.get(id)).filter(Boolean)
    : works
  if (source.length < 2) return toast('需要两幅不同的达标作品才能对照')
  const pool = (role) => source.filter((s) => inRole(s.model, role))
  const roles = roleOptions(
    source.map((s) => s.model),
    '全部模型',
  ).filter(([id]) => pool(id).length >= 2)
  const role = roles.some(([id]) => id === initialRole) ? initialRole : 'all'
  let pair = []
  let blind = false
  drawer(
    '作品对照',
    `<div class="art-compare">
    <p>隐藏名称后随机排列两幅达标作品，也可以选择同一时刻的静帧看细节。对照结果不计分。</p>
    <div class="line pair-bar">
      <div class="row">
        <select id="pairRole" aria-label="对照模型分组" ${selected ? 'hidden' : ''}>${opts(roles, role)}</select>
        <select id="pairEffort" aria-label="对照思考档" ${selected ? 'hidden' : ''}></select>
        ${selected ? '<span>在所选的 ' + source.length + ' 幅作品中对照</span>' : ''}
      </div>
      <div class="row">
        <button class="btn" id="blind"></button>
        <select id="pairTime" aria-label="画面对照时刻">${opts(
          [
            ['', '播放动画'],
            ...frames.map((t, i) => [String(i), '静帧 · ' + t + ' 秒']),
          ],
          isPaused() ? '0' : '',
        )}</select>
      </div>
    </div>
    <div id="pairStage"></div>
    <p id="pairNote"></p>
  </div>`,
  )
  function options() {
    const group = pool($('pairRole').value)
    const match = $('pairEffort').value
    return match ? group.filter((s) => s.effort === match) : group
  }
  function draw() {
    const list = options()
    $('blind').innerHTML = blind
      ? icon('eye') + ' 揭晓模型'
      : icon('eye-off') + ' 隐藏名称'
    $('blind').setAttribute('aria-pressed', blind)
    $('pairStage').innerHTML = pair
      .map((s, i) => {
        const letter = i ? 'B' : 'A'
        const alternatives = list.filter((w) => w.sample !== pair[1 - i].sample)
        const choices = alternatives.map((w) => {
          const dup = list.some(
            (other) =>
              other !== w &&
              w.model === other.model &&
              w.effort === other.effort,
          )
          const name = model(w.model) + ' · ' + w.effort
          return [w.sample, dup ? name + ' · ' + w.sample : name]
        })
        return `<section>
        <div class="pair-choice"><b>${letter}</b>${
          blind
            ? ''
            : `<select data-side="${i}" aria-label="作品 ${letter}" ${choices.length < 2 ? 'disabled' : ''}>${opts(choices, s.sample)}</select>`
        }
        </div>
        ${preview(s, { eager: true, anonymous: blind, stillFrame: $('pairTime').value !== '' })}
        ${
          blind
            ? ''
            : `<div class="pair-credit">
          <small>${roleName(s.model)} · ${esc(s.harness)} · ${esc(credit(s.author))}</small>
          <button class="text-link" data-detail="${i}">作品详情 ${icon('chevron-right')}</button>
        </div>`
        }
      </section>`
      })
      .join('')
    $('pairNote').textContent =
      pair[0].effort === pair[1].effort
        ? '两幅作品的思考档均为 ' +
          pair[0].effort +
          '。同名档位在不同模型中的含义可能不同。'
        : '两幅作品使用了不同的思考档。'
  }
  function choose() {
    const list = options()
    const first = list[0]
    // Prefer two different models when the current filter permits it.
    const second =
      list.find(
        (s) => s.model !== first.model && s.harness !== first.harness,
      ) ||
      list.find((s) => s.model !== first.model) ||
      list[1]
    pair = [first, second]
    blind = false
    draw()
  }
  function filter() {
    const group = pool($('pairRole').value)
    const efforts = orderedEfforts(group.map((s) => s.effort)).filter(
      (e) =>
        unique(group.filter((s) => s.effort === e).map((s) => s.model)).length >
        1,
    )
    const current = $('pairEffort').value
    const effort = selected
      ? ''
      : efforts.includes(current)
        ? current
        : efforts.includes('high')
          ? 'high'
          : efforts[0] || ''
    $('pairEffort').innerHTML = opts([['', '全部思考档'], ...efforts], effort)
    choose()
  }
  $('pairRole').onchange = filter
  $('pairEffort').onchange = choose
  $('pairStage').onchange = (e) => {
    const side = e.target.dataset.side
    pair[side] = byId.get(e.target.value)
    draw()
    $('pairStage')
      .querySelector('[data-side="' + side + '"]')
      .focus({ preventScroll: true })
  }
  $('pairStage').onclick = (e) => {
    const b = e.target.closest('[data-detail]')
    if (b) open(pair[b.dataset.detail])
  }
  // The CI contact sheet has 400×300 tiles and two-pixel gutters.
  // Let both views show precisely the same offset, even in reduced motion.
  $('pairTime').onchange = () => {
    const frame = Number($('pairTime').value)
    const stage = $('pairStage')
    stage.style.setProperty(
      '--frame-x',
      ((-(frame % 3) * 402) / 400) * 100 + '%',
    )
    stage.style.setProperty(
      '--frame-y',
      ((-Math.floor(frame / 3) * 302) / 300) * 100 + '%',
    )
    draw()
  }
  $('blind').onclick = () => {
    blind = !blind
    if (blind && Math.random() < 0.5) pair.reverse()
    draw()
  }
  filter()
}
