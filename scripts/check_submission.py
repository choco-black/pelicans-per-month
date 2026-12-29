"""Validate a PR from the trusted main checkout. Treat Git blobs as data only."""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from ppm import ANON_ID, passed_gates, public_art, samples
from svg_v1 import check_html

MAX_BATCH = 10
LIMITS = {'metadata.json': 4096, 'pelican.html': 512000}
VISUAL_TEXT = 'Original work: no copied answer or fabricated usage'
VISUAL = f'- [x] {VISUAL_TEXT}'
RELAY = '- [x] Anonymous relay: author consent and public files reviewed'
PLACEHOLDER = re.compile(r'<\s*(?:[a-zA-Z\u4e00-\u9fff]|\.{2,}|…)[^>\n]*>')


@dataclass(frozen=True)
class BaselineIndex:
    dirs: frozenset[str]
    html_hashes: frozenset[str]
    anon_hashes: frozenset[str]
    public_hashes: frozenset[str]


def git(*args):
    return subprocess.check_output(['git', *args])


def has_commit(sha):
    return subprocess.run(
        ['git', 'cat-file', '-e', f'{sha}^{{commit}}'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ).returncode == 0


def _read_blobs(oids):
    if not oids:
        return []
    query = ''.join(f'{oid}\n' for oid in oids).encode('ascii')
    out = subprocess.check_output(['git', 'cat-file', '--batch'], input=query)
    pos = 0
    blobs = []
    for expected_oid in oids:
        nl = out.index(b'\n', pos)
        header = out[pos:nl].decode('ascii').split()
        if len(header) != 3 or header[0] != expected_oid or header[1] != 'blob':
            raise ValueError(f'无法读取基线对象: {expected_oid}')
        size = int(header[2])
        start = nl + 1
        end = start + size
        if end >= len(out) or out[end:end + 1] != b'\n':
            raise ValueError(f'基线对象读取异常: {expected_oid}')
        blobs.append(out[start:end])
        pos = end + 1
    if pos != len(out):
        raise ValueError('基线对象流长度异常')
    return blobs


def baseline_index(ref, *, include_public=False):
    """Build a fast index of baseline submission dir names and pelican.html SHA-256s."""
    raw = git('ls-tree', '-r', '-z', ref, '--', 'submissions')
    dirs = set()
    html_items = []
    for entry in raw.split(b'\0'):
        if not entry:
            continue
        meta, rel = entry.split(b'\t', 1)
        mode, kind, oid = meta.decode('ascii').split()
        rel_path = os.fsdecode(rel)
        if kind != 'blob' or mode != '100644':
            raise ValueError(f'基线 submissions/ 包含非普通文件: {rel_path}')
        parts = rel_path.split('/')
        if (len(parts) < 2 or parts[0] != 'submissions'
                or any(p in ('', '.', '..') or '\\' in p or ':' in p for p in parts)):
            raise ValueError(f'基线 submissions/ 路径异常: {rel_path}')
        if len(parts) == 2:
            if parts[1] == '.gitkeep':
                continue
            raise ValueError(f'基线 submissions/ 包含未知顶层文件: {rel_path}')
        if len(parts) >= 3:
            dirs.add(parts[1])
            if len(parts) == 3 and parts[2] == 'pelican.html':
                html_items.append((parts[1], oid))

    html_hashes = set()
    anon_hashes = set()
    public_hashes = set()
    if html_items:
        blobs = _read_blobs([oid for _, oid in html_items])
        for (dir_name, _), blob in zip(html_items, blobs, strict=True):
            digest = hashlib.sha256(blob.strip()).hexdigest()
            html_hashes.add(digest)
            if ANON_ID.fullmatch(dir_name.partition('_')[0]) is not None:
                anon_hashes.add(hashlib.sha256(blob.replace(b'\r\n', b'\n').strip()).hexdigest())
            if include_public:
                pub = public_art(check_html(blob))
                public_hashes.add(hashlib.sha256(pub.strip()).hexdigest())

    return BaselineIndex(
        dirs=frozenset(dirs),
        html_hashes=frozenset(html_hashes),
        anon_hashes=frozenset(anon_hashes),
        public_hashes=frozenset(public_hashes),
    )


def is_complete_submission_deletions(base, sub_changes):
    if not all(status == 'D' for _, _, _, status in sub_changes):
        return False
    deleted_by_dir = {}
    for path, _, _, _ in sub_changes:
        parts = path.split('/')
        if len(parts) != 3 or parts[0] != 'submissions' or not parts[1] or not parts[2]:
            return False
        deleted_by_dir.setdefault(parts[1], set()).add(path)
    base_by_dir = {}
    for entry in git('ls-tree', '-r', '-z', base, '--', 'submissions').split(b'\0'):
        if not entry:
            continue
        _, rel = entry.split(b'\t', 1)
        rel_path = os.fsdecode(rel)
        parts = rel_path.split('/')
        if len(parts) >= 3 and parts[0] == 'submissions' and parts[1] in deleted_by_dir:
            base_by_dir.setdefault(parts[1], set()).add(rel_path)
    return all(base_by_dir.get(d) and deleted_paths == base_by_dir[d]
               for d, deleted_paths in deleted_by_dir.items())


def is_pelican_title(text):
    low = (text or '').lower()
    return low.startswith('pelican:') or bool(re.match(r'^pelican\s+batch\b', low))


def fields(m):
    return {'Spec': m['spec'], 'Version': m['version'], 'Setup': m['setup'],
            'Duration-ms': str(m['duration_ms']) if m['duration_ms'] is not None else 'null'}


def title(m):
    return f"Pelican: {m['model']} / {m['harness']} / {m['effort']}"


def batch_title(entries):
    models = sorted({m['model'] for m in entries})
    harnesses = sorted({m['harness'] for m in entries})
    model_part = ', '.join(models[:3]) + (' 等' if len(models) > 3 else '')
    harness_part = ', '.join(harnesses[:3]) + (' 等' if len(harnesses) > 3 else '')
    return f'Pelican Batch ({len(entries)}): {model_part} / {harness_part}'


def check_batch_title(pr_title, count):
    prefix = f'Pelican Batch ({count}): '
    if not pr_title.startswith(prefix):
        raise ValueError(f'批量投稿 PR 标题须以 "{prefix}" 开头')
    summary = pr_title[len(prefix):].strip()
    if not summary or PLACEHOLDER.search(summary) or summary in ('...', '…'):
        raise ValueError('批量投稿 PR 标题缺少有效摘要，请替换占位符')


def check_body(body, m, *, anonymous=False):
    lines = [line.strip() for line in body.splitlines()]
    if lines.count(RELAY) != int(anonymous):
        raise ValueError('匿名代投须使用 scripts/relay.py 生成的确认声明')
    for key, expected in {**fields(m), 'Method': None, 'Usage': None}.items():
        prefix = f'- {key}:'
        values = [s[len(prefix):].strip() for s in lines if s.startswith(prefix)]
        if len(values) != 1 or not values[0] or PLACEHOLDER.search(values[0]) or values[0] in ('...', '…'):
            raise ValueError(f'PR 正文请按模板填写且只填写一次 {prefix}，替换占位符')
        if expected is not None and values[0] != expected:
            raise ValueError(f'PR 正文应为 {prefix} {expected}')
    if sum(line in (f'- [x] {VISUAL_TEXT}', f'- [X] {VISUAL_TEXT}') for line in lines) != 1:
        raise ValueError('请确认原创且计量真实')


def check_batch_body(body, expected_names, *, anonymous=False):
    lines = [line.strip() for line in body.splitlines()]
    if lines.count(RELAY) != int(anonymous):
        raise ValueError('匿名代投须使用 scripts/relay.py 生成的确认声明')
    expected_fields = {
        'Spec': 'v1',
        'Count': str(len(expected_names)),
        'Submissions': None,
        'Method': None,
        'Usage': None,
    }
    parsed = {}
    for key, expected in expected_fields.items():
        prefix = f'- {key}:'
        values = [s[len(prefix):].strip() for s in lines if s.startswith(prefix)]
        if len(values) != 1 or not values[0] or PLACEHOLDER.search(values[0]) or values[0] in ('...', '…'):
            raise ValueError(f'PR 正文请按模板填写且只填写一次 {prefix}，替换占位符')
        if expected is not None and values[0] != expected:
            raise ValueError(f'PR 正文应为 {prefix} {expected}')
        parsed[key] = values[0]
    listed = [part.strip() for part in parsed['Submissions'].split(',')]
    if any(not item for item in listed) or len(listed) != len(set(listed)) or set(listed) != set(expected_names):
        raise ValueError('PR 正文 - Submissions: 必须与本次新增的投稿目录列表完全一致')
    if sum(line in (f'- [x] {VISUAL_TEXT}', f'- [X] {VISUAL_TEXT}') for line in lines) != 1:
        raise ValueError('请确认原创且计量真实')


def changes(base, head):
    raw = git('diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--raw',
              '-z', '--no-abbrev', f'{base}...{head}', '--').split(b'\0')
    for header, path in zip(raw[:-1:2], raw[1::2], strict=True):
        _, mode, _, oid, status = header.decode('ascii').split()
        yield os.fsdecode(path), mode, oid, status


def require_single_merge_base(base, head):
    """Reject unrelated histories or criss-cross merges with ambiguous merge bases."""
    try:
        out = git('merge-base', '--all', base, head).decode('ascii').strip()
    except subprocess.CalledProcessError as e:
        raise ValueError('PR 与目标分支无共同提交历史，请基于最新 submissions 重新创建分支') from e
    bases = [line for line in out.splitlines() if line]
    if len(bases) != 1:
        raise ValueError('PR 与目标分支存在多个分叉共同祖先（criss-cross merge），请基于最新 submissions 重新整理分支')
    return bases[0]


def is_owner_relay(pr):
    """Trust the base repository from the pull_request_target event only."""
    owner = pr['base'].get('repo', {}).get('owner', {})
    return (
        owner.get('type') == 'User'
        and isinstance(owner.get('id'), int)
        and owner['id'] == pr['user'].get('id')
        and owner.get('login', '').lower() == pr['user']['login'].lower()
    )


def parse_submission_diff(pr, diff):
    """Validate that diff consists strictly of 1..MAX_BATCH added paired submission dirs."""
    if not diff:
        raise ValueError('投稿缺少 submissions/ 文件')
    login = pr['user']['login'].lower()
    by_dir = {}
    anon_flags = set()
    for path, mode, oid, status in diff:
        if status != 'A' or mode != '100644':
            raise ValueError('只能新增普通非可执行文件，不能修改、删除或重命名历史投稿')
        parts = path.split('/')
        if len(parts) != 3 or parts[0] != 'submissions' or parts[2] not in LIMITS:
            raise ValueError('仅接受投稿目录下的 metadata.json 和 pelican.html')
        prefix, sep, stamp = parts[1].partition('_')
        is_anon = ANON_ID.fullmatch(prefix) is not None
        if is_anon and not is_owner_relay(pr):
            raise ValueError('匿名稿仅由仓库所有者代投')
        if (not sep or not re.fullmatch(r'[0-9]{8}T[0-9]{6}Z', stamp)
                or (not is_anon and ('--' in prefix or prefix != login))):
            raise ValueError(f'请使用 submissions/{login}_YYYYMMDDTHHMMSSZ/，只含 metadata.json 和 pelican.html')
        try:
            dt.datetime.strptime(stamp, '%Y%m%dT%H%M%SZ')
        except ValueError as e:
            raise ValueError(f'投稿目录时间戳无效: {parts[1]}') from e
        anon_flags.add(is_anon)
        by_dir.setdefault(parts[1], {})[parts[2]] = oid

    if len(anon_flags) > 1:
        raise ValueError('不能在同一个批量 PR 中混投匿名稿和署名稿')
    if len(by_dir) > MAX_BATCH:
        raise ValueError(f'单个 PR 最多批量提交 {MAX_BATCH} 只鹈鹕，当前包含 {len(by_dir)} 只')
    for files in by_dir.values():
        if files.keys() != LIMITS.keys():
            raise ValueError('每个投稿目录必须同时包含 metadata.json 和 pelican.html 两份文件')
    for files in by_dir.values():
        for filename, oid in files.items():
            if int(git('cat-file', '-s', oid)) > LIMITS[filename]:
                raise ValueError(f'{filename} 超过 {LIMITS[filename]} 字节')
    return by_dir, next(iter(anon_flags))


def _check_dedup_against_baseline(raw_by_dir, baseline, *, anonymous=False):
    seen_raw = set()
    seen_pub = set()
    for name in sorted(raw_by_dir):
        raw = raw_by_dir[name]
        raw_hash = hashlib.sha256(raw.strip()).hexdigest()
        if raw_hash in seen_raw or raw_hash in baseline.html_hashes:
            raise ValueError(f'{name} duplicate HTML')
        seen_raw.add(raw_hash)
        if anonymous or baseline.anon_hashes:
            pub = public_art(check_html(raw))
            if anonymous and raw.replace(b'\r\n', b'\n') != pub:
                raise ValueError(f'{name} anonymous HTML must be prepared with scripts/relay.py')
            pub_hash = hashlib.sha256(pub.strip()).hexdigest()
            if anonymous:
                if pub_hash in seen_pub or pub_hash in baseline.public_hashes:
                    raise ValueError(f'{name} duplicate HTML after anonymization')
                seen_pub.add(pub_hash)
            elif pub_hash in baseline.anon_hashes:
                raise ValueError(f'{name} duplicate HTML after anonymization')


def _write_step_summary(entries):
    if 'GITHUB_STEP_SUMMARY' not in os.environ:
        return
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf8') as f:
        if len(entries) == 1:
            m = entries[0]
            checks = m['checks']
            passed = sum(v is None for v in checks.values())
            total = len(checks)
            if passed_gates(m):
                summary_badge = (
                    f'{passed}/{total} 通过（进入图鉴/榜单）'
                    if m['qualified']
                    else f'{passed}/{total} 通过（进入默认图鉴，不进正式榜）'
                )
            else:
                summary_badge = f'{passed}/{total} 未通过（仅入实验归档，不进图鉴与榜单）'
            print(f"### v1 · {m['setup']} · {summary_badge}", file=f)
            print('、'.join(m['reasons']) or '9 项硬门禁全部通过；上游有同客户端换算依据即可上榜。', file=f)
            for check, error in checks.items():
                if error:
                    print(f'- {check}: {error}', file=f)
            return

        print(f'### v1 批量投稿（{len(entries)} 只鹈鹕）', file=f)
        for m in entries:
            checks = m['checks']
            passed = sum(v is None for v in checks.values())
            total = len(checks)
            if passed_gates(m):
                summary_badge = (
                    f'{passed}/{total} 通过（进入图鉴/榜单）'
                    if m['qualified']
                    else f'{passed}/{total} 通过（进入默认图鉴，不进正式榜）'
                )
            else:
                summary_badge = f'{passed}/{total} 未通过（仅入实验归档，不进图鉴与榜单）'
            reason_text = '、'.join(m['reasons']) or '9 项硬门禁全部通过'
            print(f"- **{m['sample']}** · `{m['model']}` / `{m['harness']}` / `{m['effort']}` · `{m['setup']}` · {summary_badge}（{reason_text}）", file=f)
            for check, error in checks.items():
                if error:
                    print(f'  - {check}: {error}', file=f)


def validate(pr, base, head):
    diff = list(changes(base, head))
    sub_changes = [(p, mode, oid, status) for p, mode, oid, status in diff
                   if p == 'submissions' or p.startswith('submissions/')]
    if not sub_changes:
        if is_pelican_title(pr['title']):
            raise ValueError('投稿缺少 submissions/ 文件。非投稿 PR 请勿使用 Pelican: 或 Pelican Batch 前缀')
        if pr['base']['ref'] == 'submissions':
            raise ValueError('非投稿 PR 请改投 main')
        return 'Repository PR'
    if pr['base']['ref'] == 'main' and not is_pelican_title(pr['title']):
        if is_complete_submission_deletions(base, sub_changes):
            return 'Repository PR'
        if all(status == 'D' for _, _, _, status in sub_changes):
            raise ValueError('在 main 上删除投稿时必须完整删除整个投稿目录，不能删除 .gitkeep 或残留单个文件')
    if pr['base']['ref'] != 'submissions':
        raise ValueError('投稿请把 PR 目标分支改为 submissions')

    require_single_merge_base(base, head)
    by_dir, anonymous = parse_submission_diff(pr, diff)
    baseline = baseline_index(base, include_public=anonymous)
    for name in sorted(by_dir):
        if name in baseline.dirs:
            raise ValueError(f'投稿目录已存在，请检查生成时间: {name}')

    ordered_names = sorted(by_dir)
    blob_requests = []
    for name in ordered_names:
        for filename in ('metadata.json', 'pelican.html'):
            blob_requests.append((name, filename, by_dir[name][filename]))
    blobs = _read_blobs([oid for _, _, oid in blob_requests])

    raw_html_by_dir = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / 'submissions'
        root.mkdir()
        for (name, filename, _), data in zip(blob_requests, blobs, strict=True):
            folder = root / name
            folder.mkdir(exist_ok=True)
            (folder / filename).write_bytes(data)
            if filename == 'pelican.html':
                raw_html_by_dir[name] = data
        try:
            _check_dedup_against_baseline(raw_html_by_dir, baseline, anonymous=anonymous)
            rows_by_name = {row['sample']: row for row in samples(root, browser=True)}
        except (ValueError, KeyError, TypeError, ET.ParseError, AttributeError) as e:
            label = ordered_names[0] if len(ordered_names) == 1 else f'批量投稿（{len(ordered_names)} 项）'
            raise ValueError(f'{label} 格式、安全或重复检查失败。请运行 python3 scripts/ppm.py 并核对 docs/TASK.md 与 docs/SPEC.md。{e}') from e

    entries = [rows_by_name[name] for name in ordered_names]
    for m in entries:
        if m['spec'] != 'v1':
            raise ValueError('新投稿请使用 v1')
        eval_status = m.get('evaluation_status')
        if eval_status == 'preflight_only':
            raise ValueError('未完成浏览器运动终审（缺少匹配的 Playwright / Chromium），禁止仅凭预检合入')
        if eval_status == 'infra_error':
            raise ValueError('浏览器运动验收发生基础设施错误，请重试 CI 检查')
        if eval_status not in ('pass', 'fail'):
            raise ValueError(f'未知浏览器验收状态: {eval_status}')

    if len(entries) == 1:
        m = entries[0]
        if pr['title'] != title(m):
            raise ValueError('请将 PR 标题改为 ' + title(m))
        check_body(pr.get('body') or '', m, anonymous=anonymous)
    else:
        check_batch_title(pr['title'], len(entries))
        check_batch_body(pr.get('body') or '', ordered_names, anonymous=anonymous)

    _write_step_summary(entries)
    return 'Submission passed'


def merge_recheck(pr, base, head, latest_base):
    """Fast no-browser recheck before auto-merging onto latest origin/submissions."""
    if pr['base']['ref'] != 'submissions':
        raise ValueError('非投稿 PR 不可自动合入 submissions')
    require_single_merge_base(base, head)
    require_single_merge_base(latest_base, head)
    diff = list(changes(base, head))
    diff_latest = list(changes(latest_base, head))
    if diff_latest != diff:
        raise ValueError('submissions 分支历史与已验证 PR 差异不一致，请更新或重新触发检查')
    by_dir, anonymous = parse_submission_diff(pr, diff)
    baseline = baseline_index(latest_base, include_public=anonymous)
    for name in sorted(by_dir):
        if name in baseline.dirs:
            raise ValueError(f'投稿目录已存在于最新 submissions，请检查生成时间: {name}')
    ordered_names = sorted(by_dir)
    html_oids = [by_dir[name]['pelican.html'] for name in ordered_names]
    html_blobs = _read_blobs(html_oids)
    raw_html_by_dir = dict(zip(ordered_names, html_blobs, strict=True))
    try:
        _check_dedup_against_baseline(raw_html_by_dir, baseline, anonymous=anonymous)
    except (ValueError, KeyError, TypeError, ET.ParseError, AttributeError) as e:
        raise ValueError(f'合入前去重或安全复检失败: {e}') from e
    return 'Merge recheck passed'


def _print_draft(directories):
    if len(directories) > MAX_BATCH:
        raise ValueError(f'单个 PR 最多批量提交 {MAX_BATCH} 只鹈鹕，当前指定 {len(directories)} 个目录')
    target_names = [Path(d).name for d in directories]
    if len(target_names) != len(set(target_names)):
        raise ValueError('请勿重复指定相同的投稿目录')
    prefixes = [name.partition('_')[0] for name in target_names]
    anon_flags = {ANON_ID.fullmatch(prefix) is not None for prefix in prefixes}
    if len(anon_flags) > 1:
        raise ValueError('不能在同一个批量 PR 中混投匿名稿和署名稿')
    all_anonymous = next(iter(anon_flags))
    if not all_anonymous and len(set(prefixes)) > 1:
        raise ValueError('批量投稿的所有署名目录必须属于同一作者')

    rows = {m['sample']: m for m in samples(Path('submissions'), browser=False, evaluate_samples=set(target_names))}
    missing = [name for name in target_names if name not in rows]
    if missing:
        raise ValueError('请指定 submissions/ 下的投稿目录')

    if len(target_names) == 1:
        m = rows[target_names[0]]
        print(title(m))
        body = Path('.github/pull_request_template.md').read_text(encoding='utf8')
        for key, value in fields(m).items():
            body = re.sub(f'^- {key}: .*$', f'- {key}: {value}', body, flags=re.M)
        if all_anonymous:
            body = body.rstrip() + '\n' + RELAY.replace('- [x] ', '- [ ] ', 1)
        print(body.rstrip())
        return

    ordered_names = sorted(target_names)
    entries = [rows[name] for name in ordered_names]
    print(batch_title(entries))
    lines = [
        '- Spec: v1',
        f'- Count: {len(ordered_names)}',
        f"- Submissions: {', '.join(ordered_names)}",
        '- Method: <实际客户端调用方式和计时起止点>',
        '- Usage: <如何拆分缓存和推理 Token>',
        f'- [ ] {VISUAL_TEXT}',
    ]
    if all_anonymous:
        lines.append(RELAY.replace('- [x] ', '- [ ] ', 1))
    print('\n'.join(lines))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        '--draft',
        nargs='+',
        metavar='DIRECTORY',
        help='Print title and body for 1..10 submissions',
    )
    parser.add_argument(
        '--merge-recheck',
        action='store_true',
        help='Fast no-browser collision/dedup recheck against latest origin/submissions before auto-merge',
    )
    parser.add_argument(
        '--latest-base',
        default='refs/remotes/origin/submissions',
        help='Git ref for latest submissions branch (used with --merge-recheck)',
    )
    args = parser.parse_args()
    if args.draft:
        _print_draft(args.draft)
        return
    pr = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text(encoding='utf8'))['pull_request']
    base, head = pr['base']['sha'], pr['head']['sha']
    try:
        fetched = git('rev-parse', 'FETCH_HEAD').decode().strip()
    except subprocess.CalledProcessError as e:
        raise ValueError('PR 已更新，请查看最新一轮检查') from e
    if not has_commit(base) or fetched != head:
        raise ValueError('PR 已更新，请查看最新一轮检查')
    if args.merge_recheck:
        try:
            latest_base = git('rev-parse', args.latest_base).decode().strip()
        except subprocess.CalledProcessError as e:
            raise ValueError(f'无法解析最新目标分支引用: {args.latest_base}') from e
        print(merge_recheck(pr, base, head, latest_base))
        return
    result = validate(pr, base, head)
    print(result)
    if result == 'Submission passed' and 'GITHUB_OUTPUT' in os.environ:
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf8') as out:
            print('eligible=yes', file=out)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    try:
        main()
    except ValueError as error:
        message = str(error)[:500].replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
        raise SystemExit('::error::' + message)
