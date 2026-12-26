"""Validate a PR from the trusted main checkout. Treat Git blobs as data only."""
import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from ppm import samples

LIMITS = {'metadata.json': 4096, 'pelican.html': 512000}
VISUAL = '- [x] Original work: no copied answer or fabricated usage'


def git(*args):
    return subprocess.check_output(['git', *args])


def fields(m):
    return {'Spec': m['spec'], 'Version': m['version'], 'Duration-ms': str(m['duration_ms']) if m['duration_ms'] is not None else 'null'}


def title(m):
    return f"Pelican: {m['model']} / {m['harness']} / {m['effort']}"


def check_body(body, m):
    lines = [line.strip() for line in body.splitlines()]
    for key, expected in {**fields(m), 'Method': None, 'Usage': None}.items():
        prefix = f'- {key}:'
        values = [s[len(prefix):].strip() for s in lines if s.startswith(prefix)]
        if len(values) != 1 or not values[0] or '<' in values[0] or values[0] in ('...', '…'):
            raise ValueError(f'PR 正文请按模板填写且只填写一次 {prefix}，替换占位符')
        if expected is not None and values[0] != expected:
            raise ValueError(f'PR 正文应为 {prefix} {expected}')
    if lines.count(VISUAL) != 1:
        raise ValueError('请确认原创且计量真实')


def changes(base, head):
    raw = git('diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--raw',
              '-z', '--no-abbrev', f'{base}...{head}', '--').split(b'\0')
    for header, path in zip(raw[:-1:2], raw[1::2], strict=True):
        _, mode, _, oid, status = header.decode('ascii').split()
        yield os.fsdecode(path), mode, oid, status


def validate(pr, base, head):
    diff = list(changes(base, head))
    if not any(p == 'submissions' or p.startswith('submissions/') for p, *_ in diff):
        if pr['title'].lower().startswith('pelican:'):
            raise ValueError('投稿缺少 submissions/ 文件。开发 PR 请勿使用 Pelican: 前缀')
        if pr['base']['ref'] == 'submissions':
            raise ValueError('开发 PR 请改投 main')
        return 'Development PR'
    if pr['base']['ref'] != 'submissions':
        raise ValueError('投稿请把 PR 目标分支改为 submissions')
    if len(diff) != 2:
        raise ValueError('一次只能新增一只鹈鹕的两个文件。请将代码和其他改动拆到独立 PR')
    login = pr['user']['login'].lower()
    files = {}
    directories = set()
    for path, mode, oid, status in diff:
        if status != 'A' or mode != '100644':
            raise ValueError('只能新增普通非可执行文件，不能修改、删除或重命名历史投稿')
        parts = path.split('/')
        if (len(parts) != 3 or parts[0] != 'submissions' or parts[2] not in LIMITS
                or not re.fullmatch(re.escape(login) + r'_[0-9]{8}T[0-9]{6}Z', parts[1])):
            raise ValueError(f'请使用 submissions/{login}_YYYYMMDDTHHMMSSZ/，只含 metadata.json 和 pelican.html')
        directories.add(parts[1])
        files[parts[2]] = oid
    if len(directories) != 1 or files.keys() != LIMITS.keys():
        raise ValueError('两份文件必须在同一个新目录内')
    name = directories.pop()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)/'submissions'
        shutil.copytree('submissions', root)
        folder = root/name
        if folder.exists():
            raise ValueError('投稿目录已存在，请检查生成时间')
        folder.mkdir()
        for filename, oid in files.items():
            if int(git('cat-file', '-s', oid)) > LIMITS[filename]:
                raise ValueError(f'{filename} 超过 {LIMITS[filename]} 字节')
            (folder/filename).write_bytes(git('cat-file', 'blob', oid))
        try:
            m = {row['sample']: row for row in samples(root)}[name]
        except (ValueError, KeyError, TypeError, ET.ParseError, AttributeError) as e:
            raise ValueError(f'{name} 格式或重复检查失败。请运行 python3 ppm.py 并核对 SPEC.md。{e}') from e
    if m['spec']!='v2':
        raise ValueError('新投稿请使用 v2')
    if pr['title'] != title(m):
        raise ValueError('请将 PR 标题改为 ' + title(m))
    check_body(pr.get('body') or '', m)
    if 'GITHUB_STEP_SUMMARY' in os.environ:
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
            passed = sum(v is None for v in m['checks'].values())
            print(f"### v2 · {passed}/{len(m['checks'])}",file=f)
            print('、'.join(m['reasons']) or '可进入统计，排名另需满足置信度。', file=f)
            for name, error in m['checks'].items():
                if error:
                    print(f'- {name} 未通过', file=f)
    return 'Submission passed'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--draft', metavar='DIRECTORY', help='Print title and body for a submission')
    args = parser.parse_args()
    if args.draft:
        rows = {m['sample']: m for m in samples(Path('submissions'))}
        m = rows.get(Path(args.draft).name)
        if not m:
            raise ValueError('请指定 submissions/ 下的投稿目录')
        print(title(m))
        body = Path('.github/pull_request_template.md').read_text(encoding='utf8')
        for key, value in fields(m).items():
            body = re.sub(f'^- {key}: .*$', f'- {key}: {value}', body, flags=re.M)
        print(body.rstrip())
        return
    pr = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['pull_request']
    base, head = pr['base']['sha'], pr['head']['sha']
    if git('rev-parse','HEAD').decode().strip()!=base or git('rev-parse','FETCH_HEAD').decode().strip()!=head:
        raise ValueError('PR 已更新，请查看最新一轮检查')
    result = validate(pr, base, head)
    print(result)
    if result == 'Submission passed' and 'GITHUB_OUTPUT' in os.environ:
        with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
            print('eligible=yes', file=out)


if __name__ == '__main__':
    try:
        main()
    except ValueError as error:
        message = str(error)[:500].replace('%','%25').replace('\r','%0D').replace('\n','%0A')
        raise SystemExit('::error::' + message)
