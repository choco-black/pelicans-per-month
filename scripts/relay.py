"""Owner-operated anonymous email intake. Never log or post the message itself."""
import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import secrets
import stat
import subprocess
import tempfile
import zipfile
import zlib
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from pathlib import Path

from check_submission import LIMITS, RELAY, VISUAL, check_body, fields, title, validate
from ppm import ANON_ID, public_art, public_metadata, samples
from svg_v1 import check_html, sanitize_and_preflight

REPOSITORY = 'klarkxy/pelicans-per-month'
REMOTE = f'https://github.com/{REPOSITORY}.git'
REPO_ROOT = Path(__file__).resolve().parent.parent
ARCHIVE_LIMIT = 1024 * 1024
MESSAGE_LIMIT = 2 * ARCHIVE_LIMIT


class RelayError(ValueError):
    """An error safe to show without exposing the source message."""


def ensure(ok, message):
    if not ok:
        raise RelayError(message)


def read_file(path, limit):
    ensure(not path.is_symlink() and path.is_file(), '缺少普通文件，或文件为符号链接')
    with path.open('rb') as f:
        data = f.read(limit + 1)
    ensure(0 < len(data) <= limit, '附件为空或过大')
    return data


def zip_files(payload):
    # Read exactly two bounded root entries. Never extract paths or preserve
    # names, dates, permissions, comments or other user-supplied ZIP fields.
    ensure(len(payload) <= ARCHIVE_LIMIT, 'ZIP 超过 1 MiB')
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        entries = z.infolist()
        ensure(len(entries) == 2 and {i.orig_filename for i in entries} == LIMITS.keys(),
               'ZIP 根目录仅接受 pelican.html 和 metadata.json')
        result = {}
        for item in entries:
            name = item.filename
            ensure(not (item.flag_bits & 1) and item.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                   and stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG)
                   and 0 < item.file_size <= LIMITS[name], 'ZIP 文件类型、压缩方式或大小不符合要求')
            with z.open(item) as f:
                data = f.read(LIMITS[name] + 1)
            ensure(len(data) == item.file_size, 'ZIP 附件损坏')
            result[name] = data
        return result


def from_email(payload):
    mail = BytesParser(policy=policy.default).parsebytes(payload)
    parts = {}
    for part in mail.walk():
        if part.get_content_maintype() == 'message':
            raise RelayError('不接收嵌套或转发的邮件附件')
        name = part.get_filename()
        if part.get_content_disposition() != 'attachment' and not name:
            continue
        ensure(name and not part.is_multipart(), '邮件附件须独立命名')
        key = 'zip' if name.lower().endswith('.zip') else name
        ensure((key == 'zip' or key in LIMITS) and key not in parts,
               '仅接受两个标准附件，或单个 ZIP')
        data = part.get_payload(decode=True)
        ensure(not part.defects and data and len(data) <= LIMITS.get(key, ARCHIVE_LIMIT),
               '邮件附件无效或过大')
        parts[key] = data
    ensure(not mail.defects, '邮件格式异常')
    if parts.keys() == {'zip'}:
        return zip_files(parts['zip'])
    ensure(parts.keys() == LIMITS.keys(), '需要 pelican.html 与 metadata.json')
    return parts


def attachments(path):
    ensure(not path.is_symlink(), '不接收符号链接')
    if path.is_dir():
        ensure({f.name for f in path.iterdir()} == LIMITS.keys(), '目录只应包含两个投稿文件')
        return {n: read_file(path / n, limit) for n, limit in LIMITS.items()}
    if path.suffix.lower() == '.eml':
        return from_email(read_file(path, MESSAGE_LIMIT))
    if path.suffix.lower() == '.zip':
        return zip_files(read_file(path, ARCHIVE_LIMIT))
    raise RelayError('输入为 .eml、.zip 或两个附件所在的目录')


def unique_json(pairs):
    obj = dict(pairs)
    ensure(len(obj) == len(pairs), 'metadata.json 中有重复字段')
    return obj


def cleaned(files):
    """Discard all free-text HTML/SVG metadata before writing a public preview."""
    try:
        html = public_art(check_html(files['pelican.html']))
        check_html(html)
        meta = json.loads(files['metadata.json'].decode('utf-8-sig'), object_pairs_hook=unique_json)
        safe = public_metadata(meta)
        ensure(len(safe) <= LIMITS['metadata.json'], 'metadata.json 过大')
    except (KeyError, ValueError, TypeError, RecursionError) as exc:
        raise RelayError('附件预检失败，请核对格式、安全限制和元数据') from exc
    return {'pelican.html': html, 'metadata.json': safe}


def description(m, method, usage):
    # Never interpolate a mail header, message body, attachment name or path.
    for line in (method, usage):
        ensure(0 < len(line.strip()) <= 400 and line.isprintable()
               and not re.search(r'[@<>\\]|://|(?:^|\s)/|(?:mailto|file):', line, re.I),
               'Method 和 Usage 仅接受脱敏后的单行简述，不含联系方式、路径或链接')
    text = '\n'.join([
        *(f'- {key}: {val}' for key, val in fields(m).items()),
        '- Method: ' + method.strip(), '- Usage: ' + usage.strip(),
        VISUAL, RELAY, '',
    ])
    check_body(text, m, anonymous=True)
    return text


def receipt(name, files, body):
    stamp = hashlib.sha256()
    for part in (name.encode(), files['metadata.json'], files['pelican.html'], body.encode()):
        stamp.update(len(part).to_bytes(8, 'big'))
        stamp.update(part)
    return stamp.hexdigest()


def prepare(source, review, method, usage):
    ensure(not review.exists() and not review.is_symlink(), '请指定全新的私有审核目录')
    ensure(not review.resolve().is_relative_to(REPO_ROOT),
           '审核目录必须在项目目录之外')
    files = cleaned(attachments(source))
    # Use relay time, never message date, source file time, address or author.
    name = 'anon--' + secrets.token_hex(8) + '_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sample = root / 'submissions' / name
        sample.mkdir(parents=True)
        for file, blob in files.items():
            (sample / file).write_bytes(blob)
        try:
            entry, = samples(sample.parent, browser=True, preview_dir=root)
        except (TypeError, ValueError, KeyError, RecursionError) as exc:
            raise RelayError('请核对提交的 v1 元数据和作品格式') from exc
        ensure(entry['evaluation_status'] in ('pass', 'fail'), '浏览器未完成终审，未生成审核包')
        body = description(entry, method, usage)
        strip = (root / f'{name}_strip.png').read_bytes()
        review.mkdir(mode=0o700, parents=True)
        dest = review / name
        dest.mkdir()
        for file, blob in files.items():
            (dest / file).write_bytes(blob)
        (review / 'PR.md').write_bytes(body.encode())
        (review / 'preview.png').write_bytes(strip)
        (review / 'preview.svg').write_bytes(check_preview(files['pelican.html']))
    print(title(entry))
    print('验收', entry['evaluation_status'], '·', name)
    print('本地审核包已生成。确认授权、计量、作品画面及全部公开文件后才可代投。')
    print('审核码', receipt(name, files, body))


def check_preview(html):
    result = sanitize_and_preflight(html)
    ensure(result.ok and result.canonical_svg_bytes, '生成预览失败')
    return result.canonical_svg_bytes


def reviewed(review, approved):
    ensure(not review.is_symlink() and review.is_dir(), '请选择本地审核目录')
    children = [p for p in review.iterdir() if p.is_dir()]
    ensure(len(children) == 1, '需要唯一的待审作品目录')
    source = children[0]
    prefix, _, stamp = source.name.partition('_')
    ensure(ANON_ID.fullmatch(prefix) and re.fullmatch(r'[0-9]{8}T[0-9]{6}Z', stamp),
           '匿名目录名不正确')
    files = attachments(source)
    body = read_file(review / 'PR.md', 8192).decode('utf8')
    ensure(receipt(source.name, files, body) == approved, '审核码不匹配，文件有变动，请重新准备并复核')
    ensure(cleaned(files) == files, '公开文件发生变动，请重新准备')
    meta = json.loads(files['metadata.json'])
    lines = body.splitlines()
    ensure(len(lines) == 8 and body == description(meta, lines[4].removeprefix('- Method: '),
                                                  lines[5].removeprefix('- Usage: ')),
           '代投文案格式不正确')
    return source.name, files, body, meta


def command(args, *, payload=None, env=None):
    process = subprocess.run(args, input=payload, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=env, timeout=180)
    if process.returncode:
        raise RelayError(f'{args[0]} {args[1]} 失败。请检查网络、GitHub CLI 登录和仓库权限')
    return process.stdout.decode('utf8').strip()


def identity():
    user = json.loads(command(['gh', 'api', '--hostname', 'github.com', 'user']))
    repo = json.loads(command(['gh', 'api', '--hostname', 'github.com', 'repos/' + REPOSITORY]))
    ensure(repo['full_name'].lower() == REPOSITORY and repo['owner']['type'] == 'User'
           and repo['owner']['id'] == user['id'] and repo['owner']['login'] == user['login'],
           '仅允许仓库所有者代投')
    return user


def public_commit(base, name, files, login, uid):
    # The temporary repository has no contributor history or private input.
    command(['git', 'read-tree', base])
    for filename, blob in files.items():
        oid = command(['git', 'hash-object', '-w', '--stdin'], payload=blob)
        command(['git', 'update-index', '--add', '--cacheinfo',
                 f'100644,{oid},submissions/{name}/{filename}'])
    tree = command(['git', 'write-tree'])
    env = dict(os.environ)
    for field in ('AUTHOR', 'COMMITTER'):
        env[f'GIT_{field}_NAME'] = login
        env[f'GIT_{field}_EMAIL'] = f'{uid}+{login}@users.noreply.github.com'
        env.pop(f'GIT_{field}_DATE', None)
    return command(['git', 'commit-tree', tree, '-p', base, '-m', 'Anonymous pelican relay'], env=env)


def publish(review, approved):
    name, files, body, meta = reviewed(review, approved)
    user = identity()
    login, uid = user['login'], user['id']
    pr = dict(user={'login': login, 'id': uid}, title=title(meta), body=body,
              base={'ref': 'submissions', 'repo': {'owner': {'login': login, 'type': 'User', 'id': uid}}})
    branch = 'relay/' + name
    with tempfile.TemporaryDirectory() as tmp:
        with contextlib.chdir(tmp):
            command(['git', 'init', '--quiet'])
            command(['git', 'fetch', '--no-tags', '--depth=1', REMOTE, 'refs/heads/submissions'])
            base = command(['git', 'rev-parse', 'FETCH_HEAD'])
            head = public_commit(base, name, files, login, uid)
            # Reuse the same release checks against the current intake baseline
            # before even a public branch exists.
            try:
                validate(pr, base, head)
            except ValueError as exc:
                raise RelayError('提交前验收或与现有投稿的去重检查失败，未推送') from exc
            command(['git', 'push', REMOTE, head + ':refs/heads/' + branch])
            print('已公开代投分支', branch)
            url = command(['gh', 'pr', 'create', '--draft', '--repo', 'github.com/' + REPOSITORY,
                           '--base', 'submissions', '--head', branch,
                           '--title', pr['title'], '--body-file', '-'], payload=body.encode())
            print(url)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    intake = commands.add_parser('prepare', help='只在本机准备预览与待审文件')
    intake.add_argument('source', type=Path)
    intake.add_argument('review', type=Path)
    intake.add_argument('--method', required=True)
    intake.add_argument('--usage', required=True)
    submit = commands.add_parser('publish', help='公开已审核的分支，并创建草稿 PR')
    submit.add_argument('review', type=Path)
    submit.add_argument('--reviewed', required=True, metavar='SHA256',
                        help='确认已获授权且核对过全部公开内容，传入本地审核码')
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.source, args.review, args.method, args.usage)
    else:
        publish(args.review, args.reviewed)


if __name__ == '__main__':
    try:
        main()
    except RelayError as err:
        raise SystemExit(str(err)) from None
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError,
            zipfile.BadZipFile, zlib.error, EOFError):
        # Do not echo raw email values, private paths, or subprocess output.
        raise SystemExit('代投失败。请检查附件、浏览器、基线重复情况和 GitHub 权限。') from None
