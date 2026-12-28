import { esc, fmt } from './ui.js'
import { usageProfile, quotaProjection } from './model.js'

const percent = (n) => (n == null ? '计量不足' : (n * 100).toFixed(2) + '%')
const tokens = (n) =>
  n >= 1e8 ? (n / 1e8).toFixed(2) + ' 亿' : fmt(Math.round(n))
const types = ['普通输入', '缓存读', '缓存写', '输出']

function projection(row, mix) {
  const q = quotaProjection(row, mix)
  if (!q) return ''
  return `<div class="quota">
  <strong>${esc(row.plan_name)} · 单份</strong>
  <div>标准月额度 <b>${tokens(row.monthly_tokens)} Token</b></div>
  <div>等效月额度 <b>${tokens(q.tokens)} Token</b></div>
  <div>折算倍率 <b>${Number(q.factor.toPrecision(4))}×</b></div>
  <small>标准缓存读占比 ${percent(row.standard_mix[1])}</small>
 </div>`
}

export function cacheInfo(samples, rows) {
  const { hit, mix } = usageProfile(samples)
  const quotas = rows.map((r) => projection(r, mix)).join('')
  const parts = mix
    ? types
        .map(
          (name, i) => `<div><dt>${name}</dt><dd>${percent(mix[i])}</dd></div>`,
        )
        .join('')
    : ''
  return `<section class="cache">
  <div class="line"><strong>实际缓存命中率</strong><b>${percent(hit)}</b></div>
  ${samples.length > 1 ? '<small>' + samples.length + ' 份样本</small>' : ''}
  ${
    parts
      ? `<div class="mix-bar" aria-hidden="true">${mix.map((v) => '<i style="width:' + v * 100 + '%"></i>').join('')}</div>
    <dl aria-label="占全部 Token 的比例">${parts}</dl>`
      : ''
  }
  ${quotas}
  <details><summary>计算口径</summary>
    <p>命中率 = 缓存读 ÷ 全部输入。分项占比以全部 Token 为分母。</p>
    ${quotas ? '<p>折算倍率 = 标准负载单位消耗 ÷ 实际负载单位消耗。月产量仍按单只加权消耗中位数计算。</p>' : ''}
  </details>
 </section>`
}
