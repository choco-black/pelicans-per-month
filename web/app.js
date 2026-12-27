import {
  $,
  esc,
  icons,
  icon,
  fmt,
  model,
  unique,
  opts,
  enter,
  drawer,
  reduce,
} from './ui.js'
import {
  sampleIndex,
  partitionWorks,
  previewUrl,
  stripPreviewUrl,
} from './model.js'
import { cacheInfo } from './cache.js'
import { telemetrySection, telemetrySummary } from './telemetry.js'
import { board } from './board.js'
import { matrix } from './matrix.js'

const repo = 'https://github.com/klarkxy/pelicans-per-month'
// Editorial picks, independent of rank. Missing or archived samples are skipped.
const featured = []
const preview = (s) =>
  '<img loading="lazy" src="' +
  esc(previewUrl(s.sample)) +
  '" alt="' +
  esc(model(s.model)) +
  ' 的杂技鹈鹕动态预览">'
const stripPreview = (s) =>
  '<img loading="lazy" class="strip" src="' +
  esc(stripPreviewUrl(s.sample)) +
  '" alt="' +
  esc(model(s.model)) +
  ' 6 帧关键时刻总览（0 / 0.5 / 1.25 / 2.25 / 3.5 / 4.75 秒）">'
const caption = (s) =>
  esc(model(s.model) + ' · ' + s.effort + ' · @' + s.author)

function gateSummary(s) {
  const entries = Object.entries(s.checks || {})
  const passed = entries.filter(([, v]) => v == null).length
  return `${passed}/${entries.length} 项硬门禁通过`
}

function gateList(s) {
  const entries = Object.entries(s.checks || {})
  if (!entries.length) return ''
  return (
    '<ul class="gate-list">' +
    entries
      .map(
        ([k, v]) =>
          '<li><b>' +
          esc(k) +
          '</b> · ' +
          esc(v == null ? '通过' : v) +
          '</li>',
      )
      .join('') +
    '</ul>'
  )
}

function usageSummary(s) {
  const u = s.usage || {}
  const parts = [
    ['input', '输入'],
    ['cache_read', '缓存读'],
    ['cache_write', '缓存写'],
    ['output', '输出'],
  ].map(([k, name]) => `${name} ${u[k] != null ? fmt(u[k]) : '—'}`)
  const dur =
    s.duration_ms != null
      ? (s.duration_ms / 1000).toFixed(2) + ' 秒'
      : '耗时未知'
  return parts.join(' · ') + '<br>' + dur
}

function carousel(works, open) {
  const slides = featured
    .map((id) => works.find((w) => w.sample === id))
    .filter(Boolean)
  if (!slides.length && works.length) slides.push(works.at(-1))
  if (!slides.length) return
  $('cover').innerHTML = `<div class="intro"><small>PELICANS PER MONTH</small>
 <h1>你的 AI 订阅，<br>一个月能画<em>几只鹈鹕？</em></h1>
 <p>一辆独轮车，三颗杂技球。9 项浏览器渲染硬门禁，看看每份订阅能交出多少幅达标作品。</p>
 <div class="row"><button id="prev" aria-label="上一幅">${icon('chevron-left')}</button><b id="pageNo"></b>
 <button id="next" aria-label="下一幅">${icon('chevron-right')}</button><button id="pause"></button></div></div>
 <button id="art"></button>`
  let i = 0,
    paused = reduce.matches,
    timer
  const show = (step = 0) => {
    i = (i + step + slides.length) % slides.length
    const s = slides[i]
    $('art').innerHTML = preview(s) + '<span>' + caption(s) + '</span>'
    enter($('art'), step * 12)
    $('pageNo').textContent = '0' + (i + 1) + ' / 0' + slides.length
    $('pause').innerHTML = icon(paused ? 'play' : 'pause')
    $('pause').setAttribute('aria-label', paused ? '播放轮播' : '暂停轮播')
    icons()
    clearInterval(timer)
    if (!paused && slides.length > 1)
      timer = setInterval(() => {
        if (
          !document.hidden &&
          !$('rank').hidden &&
          !$('drawer').open &&
          !$('cover').matches(':hover')
        )
          show(1)
      }, 9000)
  }
  $('prev').onclick = () => show(-1)
  $('next').onclick = () => show(1)
  $('pause').onclick = () => {
    paused = !paused
    show()
  }
  let startX,
    swiped = false
  $('art').onpointerdown = (e) => {
    startX = e.clientX
    swiped = false
  }
  $('art').onpointerup = (e) => {
    const delta = e.clientX - startX
    if (Math.abs(delta) > 48) {
      swiped = true
      show(delta < 0 ? 1 : -1)
    }
  }
  $('art').onclick = (e) => {
    if (!swiped || e.detail === 0) open(slides[i])
  }
  reduce.addEventListener('change', () => {
    paused = reduce.matches
    show()
  })
  show()
}

function start(data) {
  const { works = [], ranked = [], projections = [] } = data
  const { galleryWorks, archiveWorks } = partitionWorks(data)
  const fallback = $('fallback')
  const cards = [...fallback.querySelectorAll('.entry')]
  const byId = new Map(
    cards.map((c) => [
      c.dataset.sample ||
        c.querySelector('a')?.getAttribute('href')?.split('/').at(-2),
      c,
    ]),
  )
  const bySample = new Map(works.map((w) => [w.sample, w]))
  const archiveIds = new Set(archiveWorks.map((w) => w.sample))
  const samplesFor = (r) =>
    r.samples.map((id) => bySample.get(id)).filter(Boolean)
  let linked = null,
    origin,
    returnY

  function statusText(s) {
    const fallbackStatus = byId.get(s.sample)?.querySelector('p')?.textContent
    if (fallbackStatus) return fallbackStatus
    if (archiveIds.has(s.sample)) {
      return (
        '实验记录（未达标归档） · ' +
        ((s.reasons || []).join('、') || '验收未全过')
      )
    }
    return (s.reasons || []).length
      ? '默认图鉴 · ' + s.reasons.join('、')
      : s.harness
  }

  function thumbnail(r) {
    if (!r) return ''
    const s = bySample.get(r.samples[0])
    return s
      ? '<div class="mini">' +
          preview(s) +
          (r.samples.length > 1 ? '<sup>×' + r.samples.length + '</sup>' : '') +
          '</div>'
      : ''
  }

  function openGallery(rows) {
    linked = sampleIndex(rows)
    origin = $('rank').hidden ? 'compare' : 'rank'
    if ($('drawer').open) $('drawer').close()
    returnY = window.scrollY
    for (const f of $('filters').children) f.value = ''
    location.hash = 'gallery'
  }

  const tabs = ['rank', 'compare', 'gallery']
  $('app').innerHTML =
    `<header><nav class="wrap"><a class="brand" href="#rank"><i></i>PPM<span>鹈鹕榜</span></a>
 <div class="tabs">${tabs.map((t, i) => '<a href="#' + t + '">' + icon(['chart-no-axes-combined', 'grid-2x2', 'images'][i]) + ['排行榜', '自由比较', '默认图鉴'][i] + '</a>').join('')}</div>
 <a class="btn primary" href="${repo}/blob/main/SUBMISSION_PROMPT.md">投一只 ${icon('arrow-up-right')}</a></nav></header>
 <main class="wrap"><section id="rank"><div id="cover"></div><div id="board"></div></section>
 <section id="compare" hidden></section>
 <section id="gallery" hidden><div class="line"><h1>默认图鉴（达标作品）</h1><b id="total"></b></div>
 <div id="linked" class="line" hidden><button id="returnTo">${icon('arrow-left')} <span></span></button><button id="clearLink">查看全部达标作品</button></div>
 <div id="filters" class="row">${[
   ['model', '模型'],
   ['author', '作者'],
   ['harness', '客户端'],
   ['effort', '思考档'],
 ]
   .map(
     ([k, t]) =>
       '<select aria-label="' +
       t +
       '" name="' +
       k +
       '">' +
       opts([['', '全部' + t], ...unique(galleryWorks.map((w) => w[k]))]) +
       '</select>',
   )
   .join('')}</div><div id="grid"></div>
 <details id="archiveBox" class="archive-box" hidden><summary id="archiveSummary"></summary>
 <p>以下投稿通过了安全与格式检查，但未全部通过 9 项浏览器运动硬门禁；为避免幸存者偏差予以留档，不进入默认图鉴和任何榜单。</p>
 <div id="archiveGrid" class="archive-grid"></div></details></section>
 <footer><p>纯娱乐，不构成购买建议。只用 9 项硬门禁全过的纯净作品估算产量，不统计成功率。每日北京时间 00:00 启动更新。</p>
 <div class="row"><a href="${repo}/blob/main/TASK.md">题面</a><a href="${repo}/blob/main/SPEC.md">计算规范</a><a href="report.json">数据 JSON</a><a href="${repo}">GitHub ↗</a></div></footer></main>
 <dialog id="drawer"><button id="close" aria-label="关闭">${icon('x')}</button><div id="content"></div></dialog><div role="status" id="status"></div>`
  $('close').onclick = () => $('drawer').close()
  $('drawer').onclose = () => $('content').replaceChildren()

  function workCardHtml(s) {
    const setupLabel = s.setup === 'clean' ? '纯净环境' : '非纯净环境'
    const archived = archiveIds.has(s.sample)
    return `<article class="entry work-detail${archived ? ' archived' : ''}">
      ${preview(s)}
      <strong>${esc(s.model)}</strong>
      <small>${esc([s.harness, s.effort, setupLabel, '@' + s.author].join(' · '))}</small>
      <p>${esc(statusText(s))}</p>
      <small>${usageSummary(s)}</small>
      ${telemetrySection(s.profile)}
      <details open><summary>6 帧关键时刻总览（0 / 0.5 / 1.25 / 2.25 / 3.5 / 4.75 秒）</summary>${stripPreview(s)}</details>
      <details${archived ? ' open' : ''}><summary>${esc(gateSummary(s))}</summary>${gateList(s)}</details>
      <a href="${repo}/blob/main/submissions/${encodeURIComponent(s.sample)}/pelican.html">作品源码 ↗</a>
    </article>`
  }

  function work(s) {
    const plans = ranked.filter((r) => r.samples.includes(s.sample))
    const heading = archiveIds.has(s.sample) ? '实验记录详情（未达标归档）' : '作品详情'
    drawer(heading, workCardHtml(s) + cacheInfo([s], plans))
  }

  function detail(r) {
    const samples = samplesFor(r)
    drawer(
      r.plan_name,
      `<p>${esc(r.group.join(' · '))}</p>
   ${r.cross_client ? '<p class="projection">跨客户端估算 · 样本来自 ' + esc(r.group[1]) + '，未在目标套餐上实测。</p>' : ''}
   <h1>${fmt(r.ppm)} <small>只/月 · 单份</small></h1>
   <button class="btn primary" id="groupGallery">${icon('images')} 查看这组作品（${samples.length}）</button>
   <p>$${r.usd} / 月　·　${r.per_usd} 只/美元　·　${r.pph} 只/小时</p>
   <p>${r.n} 份样本 · ${r.authors} 位作者 · 置信度 ${esc(r.confidence)}</p>
   ${cacheInfo(samples, [r])}
   <details><summary>查看换算依据</summary><p>${esc(r.workload)} 负载<br>输入、缓存读、缓存写、输出权重分别为 ${esc(r.weights.join(' / '))}<br>数据日期 ${esc(r.data_date)}</p>
   <a href="${repo}/blob/main/SPEC.md">完整公式 ↗</a></details>
   ${samples.map((s) => workCardHtml(s)).join('')}`,
    )
    $('groupGallery').onclick = () => openGallery([r])
  }

  const links = { detail, thumbnail, openGallery }
  $('returnTo').onclick = () => {
    location.hash = origin
  }
  $('clearLink').onclick = () => {
    linked = null
    for (const f of $('filters').children) f.value = ''
    gallery()
  }

  function renderArchive() {
    const box = $('archiveBox')
    if (linked || !archiveWorks.length) {
      box.hidden = true
      $('archiveGrid').replaceChildren()
      return
    }
    const sorted = [...archiveWorks].sort((a, b) =>
      b.sample.split('_')[1].localeCompare(a.sample.split('_')[1]),
    )
    box.hidden = false
    $('archiveSummary').textContent =
      `实验记录（未达标归档 · ${sorted.length} 幅）`
    $('archiveGrid').innerHTML = sorted
      .map((w, i) => {
        const failed = Object.entries(w.checks || {})
          .filter(([, v]) => v != null)
          .map(([k]) => k)
        return (
          '<button data-ai="' +
          i +
          '">' +
          preview(w) +
          '<strong>' +
          caption(w) +
          '</strong><small>' +
          esc(gateSummary(w)) +
          (failed.length ? ' · 未过：' + esc(failed.join('、')) : '') +
          '</small><small>' +
          esc(statusText(w)) +
          '</small></button>'
        )
      })
      .join('')
    $('archiveGrid').onclick = (e) => {
      const b = e.target.closest('button')
      if (b) work(sorted[b.dataset.ai])
    }
  }

  function gallery() {
    $('linked').hidden = !linked
    if (linked)
      $('returnTo').querySelector('span').textContent =
        origin === 'rank' ? '返回排行榜' : '返回自由比较'
    const list = galleryWorks
      .filter((w) => !linked || linked.has(w.sample))
      .filter((w) =>
        [...$('filters').children].every(
          (f) => !f.value || f.value === w[f.name],
        ),
      )
      .sort((a, b) =>
        b.sample.split('_')[1].localeCompare(a.sample.split('_')[1]),
      )
    $('total').textContent = list.length + ' 幅达标作品'
    $('grid').innerHTML =
      list
        .map((w, i) => {
          const tel = telemetrySummary(w.profile)
          return (
            '<button data-i="' +
            i +
            '">' +
            preview(w) +
            '<strong>' +
            caption(w) +
            '</strong>' +
            (linked
              ? '<small>' +
                esc([...linked.get(w.sample)].join(' · ')) +
                '</small>'
              : '') +
            (tel
              ? '<small class="telemetry-summary">' + esc(tel) + '</small>'
              : '') +
            '<small>' +
            esc(statusText(w)) +
            '</small></button>'
          )
        })
        .join('') || '<p>还没有通过全部 9 项硬门禁的匹配作品。</p>'
    $('grid').onclick = (e) => {
      const b = e.target.closest('button')
      if (b) work(list[b.dataset.i])
    }
    renderArchive()
    enter($('grid'))
  }

  $('filters').onchange = gallery
  carousel(galleryWorks, work)
  let chart, table, transfer
  function route() {
    const [id, hash] = location.hash.slice(1).split('=')
    const tab = tabs.includes(id) ? id : 'rank'
    let config
    if (hash && hash.length < 100000)
      try {
        config = JSON.parse(decodeURIComponent(hash))
      } catch {}
    tabs.forEach((t, i) => {
      $(t).hidden = t !== tab
      document
        .querySelectorAll('.tabs a')
        [i].setAttribute('aria-current', t === tab ? 'page' : 'false')
    })
    const returning = tab === origin && returnY != null
    if (tab === 'gallery') gallery()
    else {
      $('grid').replaceChildren()
      $('archiveGrid').replaceChildren()
      linked = null
      if (returning) config = undefined
    }
    if (tab === 'rank') {
      if (!chart || config) {
        chart?.dispose()
        chart = board(
          ranked,
          links,
          (rows) => {
            transfer = rows
            location.hash = 'compare'
          },
          config,
        )
      }
      chart?.resize()
    }
    if (tab === 'compare' && (!table || transfer || config)) {
      matrix(ranked, links, transfer, config, projections)
      transfer = null
      table = true
    }
    enter($(tab))
    scrollTo(0, returning ? returnY : 0)
    if (tab !== 'gallery') returnY = null
  }
  $('app').hidden = false
  fallback.hidden = true
  route()
  icons()
  window.addEventListener('hashchange', route)
}
fetch('report.json')
  .then((r) => r.json())
  .then(start)
  .catch((e) => {
    console.error(e)
    $('fallback').hidden = false
    $('app').hidden = true
  })
