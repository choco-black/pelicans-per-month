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


def render(report, entries, upstream):
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime('%Y.%m.%d')
    cards = []
    for s in sorted(entries,key=lambda x:x['sample'].split('_')[1],reverse=True):
        cards.append(f"""<a class="entry" href="{REPO}/blob/main/submissions/{escape(s['sample'])}/pelican.html">
          <strong>{escape(s['model'])} ↗</strong><small>{escape(s['harness'])} · {escape(s['effort'])}</small>
          @{escape(s['author'])} · {s['duration_ms']/1000:.1f} 秒</a>""")
    ranked = table(report['ranked']) or """<div class="empty"><strong>等待首组达标样本</strong>
    <p>同一模型、客户端和思考档至少需要 2 位作者提交 5 份完整样本，且最终置信度达到中档。</p></div>"""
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
