"""Publish only a generated dashboard and JSON, never contributor HTML."""
import json
import shutil
import datetime as dt
from html import escape
from pathlib import Path
from ppm import samples

REPO = 'https://github.com/klarkxy/pelicans-per-month'


def table(rows):
    if not rows:
        return ''
    content = []
    maximum = max(1, max(r['ppm'] for r in rows))
    for r in sorted(rows,key=lambda x:-x['ppm']):
        model,client,effort = map(escape,r['group'])
        content.append(f"""<tr><td><strong>{escape(r['plan'])}</strong>
        <small>{model} · {client} · {effort}</small></td>
        <td>${r['usd']:,.2f}</td><td><b>{r['ppm']:,}</b>
        <meter min="0" max="{maximum}" value="{r['ppm']}"></meter></td>
        <td>{r['per_usd']:,.2f}</td><td>{r['pph']:,.1f}</td>
        <td>{r['n']} / {r['authors']}</td><td>{escape(r['confidence'])}</td></tr>""")
    return """<div class="scroll"><table><thead><tr><th>套餐与配置</th><th>月费</th>
    <th>只 / 月 ↓</th><th>只 / 美元</th><th>只 / 小时</th><th>样本 / 作者</th>
    <th>置信度</th></tr></thead><tbody>""" + ''.join(content) + '</tbody></table></div>'


def preview(raw):
    """Rebuild an image from checked XML. Never serve HTML or user-controlled URLs."""
    import base64
    import xml.etree.ElementTree as ET
    from ppm import check_html
    from acceptance import SVG
    svg = check_html(raw)
    for n in svg.iter():
        n.tag = n.tag.removeprefix(SVG)
        n.tail = None
        n.text = None
    svg.set('xmlns',SVG[1:-1])
    return 'data:image/svg+xml;base64,'+base64.b64encode(ET.tostring(svg,encoding='utf-8')).decode()


def card(s,report):
    sample = s['sample']
    path = Path('submissions')/sample/'pelican.html'
    image = f'<img loading="lazy" alt="作品预览" src="{preview(path.read_bytes())}">' if path.exists() else ''
    group = tuple(s[k] for k in ('model','harness','effort'))
    reasons = s.get('reasons',[])
    if reasons:
        status = '仅展出 · '+'、'.join(reasons)
    elif any(tuple(r['group'])==group for r in report['ranked']):
        status = '已参与排名'
    elif any(tuple(r['group'])==group for r in report['estimates']):
        status = '仅展出 · 置信度低'
    elif any(tuple(r['group'])==group for r in report.get('skipped',[])):
        status = '仅展出 · 暂无可用换算'
    else:
        status = '仅展出 · 样本或置信度不足'
    checks = s.get('checks',{})
    summary = f"{sum(v is None for v in checks.values())}/{len(checks)} 项通过" if checks else '旧版'
    detail = ''.join(f'<li>{escape(k)} · {escape(v or "通过")}</li>' for k,v in checks.items())
    usage = ' · '.join(f"{name} {s['usage'][k] if s['usage'][k] is not None else '—'}"
                       for k,name in zip(('input','cache_read','cache_write','output'),('输入','缓存读','缓存写','输出')))
    duration = f"{s['duration_ms']/1000:.2f} 秒" if s['duration_ms'] is not None else '耗时未知'
    return f"""<article class="entry">{image}<strong>{escape(s['model'])}</strong>
      <small>{escape(s['harness'])} · {escape(s['effort'])} · @{escape(s['author'])}</small>
      <p>{escape(status)}</p><small>{usage}<br>{duration}</small>
      <details><summary>{summary}</summary><ul>{detail}</ul></details>
      <a href="{REPO}/blob/main/submissions/{escape(sample)}/pelican.html">作品源码 ↗</a></article>"""


def render(report, entries, upstream):
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime('%Y.%m.%d')
    cards = []
    for s in sorted(entries,key=lambda x:x['sample'].split('_')[1],reverse=True):
        cards.append(card(s,report))
    ranked = table(report['ranked']) or """<div class="empty"><strong>等待首组达标样本</strong>
    <p>同一模型、客户端和思考档至少需要 2 位作者提交 5 份全过且计量完整的样本，且最终置信度达到中档。</p></div>"""
    estimates = table(report['estimates'])
    template = Path('site.html').read_text(encoding='utf8')
    return template.replace('@REPO@',REPO).replace('@DATE@',today).replace(
        '@COUNT@',str(len(entries))).replace('@AUTHORS@',str(len({s['author'] for s in entries}))).replace(
        '@PLANS@',str(len(report['ranked']))).replace('@UPSTREAM@',escape(upstream)).replace(
        '@RANK@',ranked).replace('@LOW@','<h2>低置信度估算</h2>'+estimates if estimates else '').replace(
        '@ENTRIES@',''.join(cards) or '<p>还没有投稿。第一只会是谁画的？</p>')


if __name__ == '__main__':
    out = Path('_site')
    if out.exists():
        shutil.rmtree(out)
    out.mkdir()
    html = render(json.loads(Path('report.json').read_text()),list(samples(Path('submissions'))),
                  Path('upstream.txt').read_text().strip())
    (out/'index.html').write_text(html,encoding='utf8')
    shutil.copyfile('report.json',out/'report.json')
