"""Publish generated dashboard, JSON, Layer-A canonical SVG previews, and CI 6-frame strips — never raw contributor HTML."""
import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import sys
from html import escape
from pathlib import Path
from urllib.parse import quote, urlencode

from acceptance import BrowserSession, render_previews
from ppm import (
    ANON_AUTHOR,
    STRIP_MANIFEST_NAME,
    engine_fingerprint,
    eval_cache_key,
    named_authors,
    passed_gates,
    read_valid_strip_png,
    samples,
)
from svg_v1 import sanitize_and_preflight

REPO = 'https://github.com/klarkxy/pelicans-per-month'
_REPO_ROOT = Path(__file__).resolve().parent.parent


def _site_template_path():
    local = Path('web') / 'site.html'
    if local.is_file():
        return local
    return _REPO_ROOT / 'web' / 'site.html'


def mail_entry():
    """A public contact address only. Never infer it from a Git identity."""
    address = os.environ.get('PPM_SUBMISSION_EMAIL', '').strip()
    if not address:
        return ''
    if not (len(address) <= 254 and '..' not in address and re.fullmatch(
            r'[A-Za-z0-9][A-Za-z0-9._+-]{0,63}@(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}',
            address)):
        print('Invalid PPM_SUBMISSION_EMAIL; email intake disabled', file=sys.stderr)
        return ''
    text = '\r\n'.join((
        '请附 pelican.html 和 metadata.json 或仅含两者的 ZIP，发送前删除本行和签名。',
        'Method（运行、隔离、自查和计时）',
        'Usage（计量来源、拆分和缺项）',
        '我确认作品原创、计量真实，授权维护者脱敏后以匿名方式公开作品、元数据和上述说明。',
    ))
    query = urlencode({'subject': 'PPM 匿名投稿', 'body': text}, quote_via=quote)
    return (f'<a id="mailEntry" href="mailto:{escape(address)}?{escape(query)}">'
            '匿名邮件投稿（收件人可见发件地址）</a>')

TELEMETRY_FIELDS = (
    ('wing_sweep_r', '翼端扫掠幅度', lambda v: f'{v:.2f} R'),
    ('ball_airborne_ratio', '腾空占比', lambda v: f'{v * 100:.1f}%'),
    ('max_simultaneous_airborne', '最大同时腾空球数', lambda v: f'{int(round(v))} 球'),
    ('mean_simultaneous_airborne', '平均同时腾空球数', lambda v: f'{v:.2f} 球'),
    ('velocity_smoothness_r_per_s', '非冲击速度平滑度', lambda v: f'{v:.2f} R/s'),
    ('post_catch_wing_response_r', '接球翼端响应', lambda v: f'{v:.2f} R'),
    ('wheel_radius_px', '拟合轮径 R', lambda v: f'{v:.1f} px'),
)


def format_telemetry_value(val, fmt_fn):
    """Format a continuous physical metric; unmeasurable values always render as '—', never 0."""
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return '—'
    if not math.isfinite(val):
        return '—'
    return fmt_fn(val)


def telemetry_block(profile):
    if not isinstance(profile, dict) or not profile:
        return ''
    items = ''.join(
        f'<div><dt>{escape(label)}</dt><dd>{escape(format_telemetry_value(profile.get(key), fn))}</dd></div>'
        for key, label, fn in TELEMETRY_FIELDS
    )
    return (
        '<section class="telemetry" aria-label="运动遥测">'
        '<small class="telemetry-note">运动遥测（纯客观物理观测，不设及格线、不打分、不排名）</small>'
        f'<dl>{items}</dl></section>'
    )


def table(rows):
    if not rows:
        return ''
    content = []
    maximum = max(1, max(r['ppm'] for r in rows))
    for r in sorted(rows, key=lambda x: -x['ppm']):
        model, client, effort = map(escape, r['group'])
        name = escape((r.get('plan_name') or '').strip() or r['plan'])
        attribution = str(r['authors'])
        if r.get('anonymous_samples'):
            attribution = f"{r['authors']} 署名 + {r['anonymous_samples']} 份匿名" if r['authors'] else '匿名'
        content.append(f"""<tr><td><strong>{name}</strong>
        <small>{model} · {client} · {effort}</small></td>
        <td>${r['usd']:,.2f}</td><td><b>{r['ppm']:,}</b>
        <meter min="0" max="{maximum}" value="{r['ppm']}"></meter></td>
        <td>{r['per_usd']:,.2f}</td><td>{r['pph']:,.1f}</td>
        <td>{r['n']} / {escape(attribution)}</td></tr>""")
    return """<div class="scroll"><table><thead><tr><th>套餐与配置</th><th>月费</th>
    <th>只 / 月 (PPM) ↓</th><th>只 / 美元 (PPU)</th><th>只 / 小时 (PPH)</th><th>样本 / 作者</th>
    </tr></thead><tbody>""" + ''.join(content) + '</tbody></table></div>'


_SAFE_SAMPLE_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
_SHA256_RE = re.compile(r'^[0-9a-f]{64}$')


def _load_strip_manifest(preview_dir):
    manifest_path = Path(preview_dir) / STRIP_MANIFEST_NAME
    try:
        if not manifest_path.is_file() or manifest_path.is_symlink():
            return None
        data = json.loads(manifest_path.read_text(encoding='utf8'))
        if not isinstance(data, dict):
            return None
        clean = {}
        for k, v in data.items():
            if (
                isinstance(k, str)
                and isinstance(v, dict)
                and isinstance(v.get('key'), str)
                and isinstance(v.get('strip_sha256'), str)
                and _SHA256_RE.fullmatch(v['strip_sha256'])
            ):
                clean[k] = {'key': v['key'], 'strip_sha256': v['strip_sha256']}
        return clean
    except (OSError, ValueError, TypeError):
        return None


def _strip_is_reusable(sample, raw, strip_path, manifest, fp=None):
    if not isinstance(manifest, dict):
        return False
    record = manifest.get(sample)
    if not isinstance(record, dict):
        return False
    if record.get('key') != eval_cache_key(raw, fp):
        return False
    expected_sha = record.get('strip_sha256')
    if not isinstance(expected_sha, str) or not _SHA256_RE.fullmatch(expected_sha):
        return False
    png_bytes = read_valid_strip_png(strip_path)
    if png_bytes is None:
        return False
    return hashlib.sha256(png_bytes).hexdigest() == expected_sha


def _invalidate_disk_manifest_entry(preview_dir, sample):
    manifest_path = Path(preview_dir) / STRIP_MANIFEST_NAME
    if not manifest_path.is_file() or manifest_path.is_symlink():
        return
    loaded = _load_strip_manifest(preview_dir)
    if loaded is None:
        try:
            manifest_path.unlink(missing_ok=True)
        except OSError:
            pass
        return
    if sample in loaded:
        loaded.pop(sample, None)
        try:
            if loaded:
                manifest_path.write_text(json.dumps(loaded, ensure_ascii=True, sort_keys=True), encoding='ascii')
            else:
                manifest_path.unlink(missing_ok=True)
        except OSError:
            pass


def ensure_previews(sample, html_path, preview_dir, session=None, *, strip_manifest=None):
    """Write Layer-A strictly rebuilt canonical SVG and CI 6-frame non-harmonic PNG strip."""
    if not isinstance(sample, str) or not _SAFE_SAMPLE_ID_RE.fullmatch(sample) or '..' in sample:
        raise ValueError(f'Unsafe sample id for preview generation: {sample!r}')
    preview_dir = Path(preview_dir).resolve()
    preview_dir.mkdir(parents=True, exist_ok=True)
    svg_path = (preview_dir / f'{sample}.svg').resolve()
    strip_path = (preview_dir / f'{sample}_strip.png').resolve()
    if not (svg_path.is_relative_to(preview_dir) and strip_path.is_relative_to(preview_dir)):
        raise ValueError(f'Preview output path escapes directory: {sample!r}')
    raw = Path(html_path).read_bytes()
    manifest = strip_manifest if strip_manifest is not None else _load_strip_manifest(preview_dir)
    has_strip = _strip_is_reusable(sample, raw, strip_path, manifest)
    preflight = sanitize_and_preflight(raw)
    if not preflight.ok or not preflight.canonical_svg_bytes:
        raise ValueError(f'Unable to sanitize {sample} for preview rendering: {preflight.error}')
    if not has_strip:
        _invalidate_disk_manifest_entry(preview_dir, sample)
        render_previews(preflight.canonical_svg_bytes, preview_dir, sample, session=session)
    svg_path.write_bytes(preflight.canonical_svg_bytes)
    return {
        'svg': f'previews/{sample}.svg',
        'strip': f'previews/{sample}_strip.png',
    }


def _card_status(s, report, archived):
    sample = s['sample']
    group = tuple(s[k] for k in ('model', 'harness', 'effort'))
    reasons = list(s.get('reasons', []))
    if s.get('setup') != 'clean' and '非纯净环境' not in reasons:
        reasons.append('非纯净环境')
    if archived:
        return '实验记录（未达标归档） · ' + ('、'.join(reasons) or '验收未全过')
    group_ranked = [r for r in report['ranked'] if tuple(r['group']) == group]
    group_estimates = [r for r in report.get('estimates', []) if tuple(r['group']) == group]
    participating = lambda rows: any('samples' not in r or sample in r['samples'] for r in rows)
    if reasons:
        return '默认图鉴 · ' + '、'.join(reasons)
    if participating(group_ranked):
        return '已参与排名'
    if any(sample in r['samples'] for r in report.get('projections', [])):
        return '默认图鉴 · 暂无同客户端套餐换算'
    if participating(group_estimates):
        return '默认图鉴 · 参考估算'
    if (group_ranked or group_estimates) and s['usage'].get('cache_write'):
        return '默认图鉴 · 缓存写暂缺费率'
    if any(tuple(r['group']) == group for r in report.get('skipped', [])):
        return '默认图鉴 · 暂无可用换算'
    return '默认图鉴 · 暂无换算'


def card(s, report, preview_dir=None, *, session=None, archived=None, strip_manifest=None):
    sample = s['sample']
    if archived is None:
        archived = not passed_gates(s)
    path = Path('submissions') / sample / 'pelican.html'
    image = ''
    strip = ''
    if preview_dir is not None and path.exists():
        previews = ensure_previews(sample, path, preview_dir, session=session, strip_manifest=strip_manifest)
        image = f'<img loading="lazy" alt="作品动态预览" src="{escape(previews["svg"])}">'
        strip = (
            f'<img loading="lazy" class="strip" alt="6 帧关键时刻总览（0 / 0.5 / 1.25 / 2.25 / 3.5 / 4.75 秒）" '
            f'src="{escape(previews["strip"])}">'
        )
    status = _card_status(s, report, archived)
    checks = s.get('checks', {})
    summary = f'{sum(v is None for v in checks.values())}/{len(checks)} 项硬门禁通过'
    detail = ''.join(f'<li>{escape(k)} · {escape(v or "通过")}</li>' for k, v in checks.items())
    usage = ' · '.join(
        f"{name} {f'{val:,}' if (val := s['usage'][k]) is not None else '—'}"
        for k, name in zip(('input', 'cache_read', 'cache_write', 'output'), ('输入', '缓存读', '缓存写', '输出'))
    )
    duration = f"{s['duration_ms'] / 1000:.2f} 秒" if s['duration_ms'] is not None else '耗时未知'
    meta = [
        escape(s['harness']),
        escape(s['effort']),
        '纯净环境' if s.get('setup') == 'clean' else '非纯净环境',
        ANON_AUTHOR if s['author'] == ANON_AUTHOR else f"@{escape(s['author'])}",
    ]
    telemetry = telemetry_block(s.get('profile'))
    kind = ' archived' if archived else ''
    return f"""<article class="entry{kind}" data-sample="{escape(sample)}">{image}<strong>{escape(s['model'])}</strong>
      <small>{' · '.join(meta)}</small>
      <p>{escape(status)}</p><small>{usage}<br>{duration}</small>
      {telemetry}
      <details><summary>{summary}</summary>{strip}<ul>{detail}</ul></details>
      <a href="{REPO}/blob/main/submissions/{escape(sample)}/pelican.html">作品源码 ↗</a></article>"""


def render(report, entries, upstream, preview_dir=None, *, session=None, strip_manifest=None):
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime('%Y.%m.%d')
    ordered = sorted(entries, key=lambda x: x['sample'].split('_')[1], reverse=True)
    gallery_entries = [s for s in ordered if passed_gates(s)]
    archive_entries = [s for s in ordered if not passed_gates(s)]

    effective_manifest = None
    needs_browser = False
    if preview_dir is not None:
        effective_manifest = strip_manifest if strip_manifest is not None else _load_strip_manifest(preview_dir)
    if preview_dir is not None and session is None:
        fp = engine_fingerprint() if isinstance(effective_manifest, dict) else None
        for s in ordered:
            html_path = Path('submissions') / s['sample'] / 'pelican.html'
            if not html_path.exists():
                continue
            strip_path = Path(preview_dir) / f"{s['sample']}_strip.png"
            if not _strip_is_reusable(s['sample'], html_path.read_bytes(), strip_path, effective_manifest, fp=fp):
                needs_browser = True
                break
    gallery_cards = []
    archive_cards = []
    if needs_browser:
        with BrowserSession() as shared_session:
            for s in gallery_entries:
                gallery_cards.append(card(s, report, preview_dir=preview_dir, session=shared_session, archived=False, strip_manifest=effective_manifest))
            for s in archive_entries:
                archive_cards.append(card(s, report, preview_dir=preview_dir, session=shared_session, archived=True, strip_manifest=effective_manifest))
    else:
        for s in gallery_entries:
            gallery_cards.append(card(s, report, preview_dir=preview_dir, session=session, archived=False, strip_manifest=effective_manifest))
        for s in archive_entries:
            archive_cards.append(card(s, report, preview_dir=preview_dir, session=session, archived=True, strip_manifest=effective_manifest))

    ranked = table(report['ranked']) or """<div class="empty"><strong>等待首组达标样本</strong>
    <p>同一模型、客户端和思考档只需 1 份纯净环境、9 项硬门禁全过且计量完整的样本，且同客户端套餐有换算依据即可上榜；当前样本/作者数会如实标出。</p></div>"""
    estimates = table(report.get('estimates', []))
    archive_html = ''
    if archive_cards:
        archive_html = (
            f'<details class="archive-section">'
            f'<summary>实验记录（未达标归档 · {len(archive_cards)} 幅）</summary>'
            '<p>以下投稿通过了 Layer A 安全与格式校验，但未全部通过 9 项浏览器运动硬门禁；'
            '为避免幸存者偏差予以留档，不进入默认图鉴和任何榜单。</p>'
            f'<div class="cards">{"".join(archive_cards)}</div></details>'
        )
    template = _site_template_path().read_text(encoding='utf8')
    tokens = {
        '@REPO@': REPO,
        '@MAIL@': mail_entry(),
        '@DATE@': today,
        '@COUNT@': str(len(gallery_entries)),
        '@AUTHORS@': str(named_authors(entries)),
        '@PLANS@': str(len(report['ranked'])),
        '@UPSTREAM@': escape(upstream),
        '@RANK@': ranked,
        '@LOW@': '<h2>参考估算</h2>' + estimates if estimates else '',
        '@ENTRIES@': ''.join(gallery_cards) or '<p>还没有通过全部 9 项硬门禁的达标投稿。第一只会是谁画的？</p>',
        '@ARCHIVE@': archive_html,
    }
    pattern = re.compile('|'.join(re.escape(k) for k in tokens))
    return pattern.sub(lambda m: tokens[m.group(0)], template)


def _prepare_site_dir(out, active_samples, *, submissions_dir=Path('submissions')):
    """Clean _site while preserving verified pre-rendered _strip.png previews for active samples."""
    out = Path(out)
    if out.is_symlink():
        raise ValueError(f'Refusing to clean symlink output directory: {out}')
    if out.exists() and not out.is_dir():
        raise ValueError(f'Output path exists and is not a directory: {out}')
    submissions_dir = Path(submissions_dir)
    previews_dir = out / 'previews'
    manifest = _load_strip_manifest(previews_dir) if previews_dir.is_dir() and not previews_dir.is_symlink() else None
    fp = engine_fingerprint() if manifest is not None else None
    verified_manifest = {}
    keep_strips = set()
    if manifest is not None:
        for sample in active_samples:
            html_path = submissions_dir / sample / 'pelican.html'
            if not html_path.is_file():
                continue
            raw = html_path.read_bytes()
            strip_item = previews_dir / f'{sample}_strip.png'
            if _strip_is_reusable(sample, raw, strip_item, manifest, fp=fp):
                verified_manifest[sample] = dict(manifest[sample])
                keep_strips.add(strip_item.name)
    if out.exists():
        for child in list(out.iterdir()):
            if child == previews_dir and child.is_dir() and not child.is_symlink():
                for item in list(child.iterdir()):
                    if item.name not in keep_strips:
                        if item.is_dir() and not item.is_symlink():
                            shutil.rmtree(item)
                        else:
                            item.unlink(missing_ok=True)
            elif child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink(missing_ok=True)
    else:
        out.mkdir(parents=True)
    previews_dir.mkdir(exist_ok=True)
    return previews_dir, verified_manifest


if __name__ == '__main__':
    out = Path('_site')
    rep = json.loads(Path('report.json').read_text(encoding='utf8'))
    entries = rep['works'] if isinstance(rep.get('works'), list) else list(samples(Path('submissions')))
    preview_dir, verified_strips = _prepare_site_dir(out, [s['sample'] for s in entries])
    html = render(
        rep,
        entries,
        Path('upstream.txt').read_text(encoding='utf8').strip(),
        preview_dir=preview_dir,
        strip_manifest=verified_strips,
    )
    (out / 'index.html').write_text(html, encoding='utf8')
    shutil.copyfile('report.json', out / 'report.json')
