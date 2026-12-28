import { $, esc, icon, model, drawer, unique } from './ui.js'
import { inRole, roleName, roleOptions, roleNames, rowInRole } from './tiers.js'
import { sampleIndex } from './model.js'

const references = [
  [
    'OpenAI',
    'https://help.openai.com/en/articles/20001354-choosing-a-model-in-chatgpt',
  ],
  [
    'Google',
    'https://docs.cloud.google.com/gemini/platform/models/gemini/choosing-a-model?hl=zh-cn',
  ],
  ['Kimi', 'https://www.kimi.com/en/help/new-user-guide/agentic-chat'],
  ['MiniMax', 'https://platform.minimax.io/docs/guides/text-generation'],
  ['DeepSeek', 'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/'],
]

export function roleBar(data, models) {
  const ids = unique([
    ...data.map((r) => r.group[0]),
    ...models.map((m) => m.model),
  ])
  return `<div class="line role-bar">
    <div id="roleTabs" role="group" aria-label="按模型定位分榜">
      ${roleOptions(ids)
        .map(
          ([role, name]) =>
            `<button data-role="${role}">${name}<span>${data.filter((r) => rowInRole(r, role)).length} 组</span></button>`,
        )
        .join('')}
    </div>
    <div class="row">
      <button class="text-link" id="rolesHelp">${icon('circle-help')} 分组依据</button>
      <button class="text-link" id="look" ${models.length < 2 ? 'hidden' : ''}>${icon('git-compare-arrows')} 作品对照</button>
    </div>
  </div>
  <button class="coverage-tip" id="coverageTip"></button>`
}

export function describeRole(data, models, role) {
  const rows = data.filter((r) => rowInRole(r, role))
  const plans = unique(rows.map((r) => r.plan)).length
  const samples = sampleIndex(rows).size
  const available = unique(rows.map((r) => r.group[0]))
  const rest = models.filter((m) => !m.plans && inRole(m.model, role)).length
  const subject =
    available.length === 1 ? model(available[0]) : available.length + ' 款模型'
  const note =
    role === 'all'
      ? '跨档混排只比较产量，快速模型和主力模型侧重不同。'
      : role === 'unknown'
        ? '这些模型的定位有待确认，暂不归入主力或快速榜。'
        : available.length
          ? `本组 ${plans} 个套餐，按 ${subject} 的 ${samples} 份样本换算。`
          : '本组暂无可换算套餐。'
  const hint = rest ? '另有 ' + rest + ' 款有作品，暂未上榜。' : ''
  $('coverageTip').innerHTML =
    `${icon('info')}<span>${esc(note + hint)}<b>${rest ? '查看分组和原因' : '查看分组'}</b></span>${icon('chevron-right')}`
  for (const btn of $('roleTabs').children) {
    btn.setAttribute('aria-pressed', role === btn.dataset.role)
  }
}

export function showRoles({ models, showModel, look }, role) {
  const groups = ['main', 'fast', 'unknown']
  if (groups.includes(role))
    groups.unshift(...groups.splice(groups.indexOf(role), 1))
  drawer(
    '模型分组与数据覆盖',
    `<div class="guide roles-guide">
    <p>主力模型侧重复杂任务、规划或综合能力。快速模型侧重响应速度、成本或批量处理。分组参考厂商公开说明，由本站按模型 ID 整理。一个套餐可以使用多款主力模型。</p>
    <p>思考档单独筛选。Luna 开到 max 仍属于快速模型。分组不衡量画质，也不改变月产量。新型号在确认定位前列为「未分类」。</p>
    ${groups
      .map((id) => {
        const items = models.filter((m) => inRole(m.model, id))
        if (!items.length) return ''
        return `<h3>${roleNames[id]}（${items.length}）</h3>
      ${items
        .map(
          (m) => `<div class="role-entry">
        <div><strong>${esc(model(m.model))}</strong><small>${esc(m.reason)}</small></div>
        <button class="text-link" data-gallery="${esc(m.model)}">${m.works.length} 幅作品 ${icon('chevron-right')}</button>
      </div>`,
        )
        .join('')}`
      })
      .join('')}
    <p>只要图鉴中有达标作品，就能查看画面。正式产量还需要完整计量和同客户端的套餐换算依据，未换算的型号不记为零。</p>
    <button class="btn primary" id="watchPair" ${models.length < 2 ? 'hidden' : ''}>${icon('git-compare-arrows')} 作品对照</button>
    <h3>厂商模型说明</h3>
    <div class="row">${references.map(([title, url]) => `<a href="${url}" target="_blank" rel="noopener noreferrer">${title} ↗</a>`).join('')}</div>
  </div>`,
  )
  for (const b of $('content').querySelectorAll('[data-gallery]'))
    b.onclick = () => showModel(b.dataset.gallery)
  $('watchPair').onclick = () => look(role)
}

export function roleTag(id) {
  return `<span class="role-tag">${roleName(id)}</span>`
}
