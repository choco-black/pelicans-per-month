import { $, esc, icon, model, drawer, unique } from './ui.js'
import { inRole, roleName, roleOptions, roleNames, rowInRole } from './tiers.js'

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
  const ids = unique(data.map((r) => r.group[0]))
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
      <button class="text-link" id="rolesHelp">${icon('layers')} 模型覆盖</button>
      <button class="text-link" id="look" ${models.length < 2 ? 'hidden' : ''}>${icon('git-compare-arrows')} 作品对照</button>
    </div>
  </div>`
}

export function selectRole(role) {
  for (const btn of $('roleTabs').children) {
    btn.setAttribute('aria-pressed', role === btn.dataset.role)
  }
}

function modelEntry(m) {
  const name = esc(model(m.model))
  return `<tr class="role-entry">
    <th scope="row">${name}</th>
    <td>${
      m.plans ||
      `<details>
      <summary aria-label="${name} 未上榜原因">未上榜</summary>
      <span>${esc(m.reason)}</span>
    </details>`
    }</td>
    <td><button class="text-link" data-gallery="${esc(m.model)}" aria-label="查看 ${name} 的 ${m.works.length} 幅作品">${m.works.length} ${icon('chevron-right')}</button></td>
  </tr>`
}

export function showRoles({ models, showModel, look }, role) {
  const groups = ['main', 'fast', 'unknown']
  if (groups.includes(role))
    groups.unshift(...groups.splice(groups.indexOf(role), 1))
  drawer(
    '模型覆盖',
    `<div class="roles-guide">
    <table class="role-table">
      <thead><tr><th scope="col">模型</th><th scope="col">套餐情景</th><th scope="col">达标作品</th></tr></thead>
      ${groups
        .map((id) => {
          const items = models.filter((m) => inRole(m.model, id))
          if (!items.length) return ''
          return `<tbody>
          <tr><th scope="rowgroup" colspan="3">${roleNames[id]}　${items.filter((m) => m.plans).length} / ${items.length} 上榜</th></tr>
          ${items.map(modelEntry).join('')}
        </tbody>`
        })
        .join('')}
    </table>
    <details class="role-sources"><summary>分组依据</summary>
      <p>按型号的产品定位分组，与思考档、样本数和画质无关。未确认的型号单列。</p>
      <div class="row">${references.map(([title, url]) => `<a href="${url}" target="_blank" rel="noopener noreferrer">${title} ↗</a>`).join('')}</div>
    </details>
    <button class="btn" id="watchPair" ${models.length < 2 ? 'hidden' : ''}>${icon('git-compare-arrows')} 作品对照</button>
  </div>`,
  )
  for (const b of $('content').querySelectorAll('[data-gallery]'))
    b.onclick = () => showModel(b.dataset.gallery)
  $('watchPair').onclick = () => look(role)
}

export function roleTag(id) {
  return `<span class="role-tag">${roleName(id)}</span>`
}
