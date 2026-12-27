#!/usr/bin/env python3
"""The release pipeline (.github/workflows/release.yml, release-check.yml). See docs/RELEASING.md.

  release.py check <main|stable>                 gate for a pull request into that branch
  release.py plan <branch> <sha> [--dry-run]     decides what a run does; writes action, version, tag to GITHUB_OUTPUT
  release.py preview <pkg> <out_dir>             writes the title, the body and the Discord payload, sends nothing
  release.py publish <sha> <pkg>                 draft with the PKG, check of the upload, then publish

Env: GITHUB_REPOSITORY, GH_TOKEN (read for check and plan, contents: write for publish, not used by preview).
The pipeline never makes a commit and never changes a branch: the tag points to the commit that people pushed.
"""
import argparse
import hashlib
import os
import sys
import time
from pathlib import Path

import discord
import notes
from github_api import ApiError, GitHub

ROOT = Path(__file__).resolve().parents[2]
BRANCH_KIND = {'main': 'stable', 'stable': 'beta'}
# Body of a draft until it is published. A draft without it was made by a person and is never touched.
DRAFT_MARKER = '<!-- vcfg release pipeline: unfinished draft -->'


class ReleaseError(Exception):
    pass


def read_version(root):
    version = notes.read(Path(root) / 'VERSION').strip()
    if notes.version_kind(version) is None:
        raise ReleaseError(f'VERSION is {version[:40]!r}. It must be X.Y[.Z] or X.Y[.Z]-betaN / -rcN.')
    return version


def gate(root, version):
    errors = notes.check(root, version)
    if errors:
        raise ReleaseError(f'v{version} cannot be released:\n' + '\n'.join('- ' + error for error in errors))


def decide(root, branch, version, tag_commit, released, sha):
    """(action, reason) for a push; action is release, announce or nothing. ReleaseError when the push is wrong.

    Only the state of this commit counts, never the runs before it: when GitHub drops a waiting run for a newer push,
    the newer one still releases its VERSION if that has no tag.
    """
    if branch not in BRANCH_KIND:
        raise ReleaseError(f'Releases are made from main and stable only, not from {branch}.')
    right_kind, tag = notes.version_kind(version) == BRANCH_KIND[branch], f'v{version}'
    if not right_kind and branch == 'main':
        return 'nothing', f'VERSION is {version}, a test version. main releases only X.Y[.Z]; test versions go to stable.'
    if tag_commit:
        if right_kind and released and tag_commit == sha:
            return 'announce', f'{tag} is already released from this commit. Only the Discord announcement is checked.'
        return 'nothing', f'The tag {tag} already exists. To make a new release, change VERSION.'
    if not right_kind:
        raise ReleaseError(f'VERSION is {version}. stable releases only X.Y[.Z]-betaN or -rcN.')
    gate(root, version)
    return 'release', f'{tag} is new and its files are complete: it is released as ' + (
        'a pre-release.' if branch == 'stable' else 'the latest release.')


def report(text):
    print(text)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as stream:
            stream.write(text + '\n\n')


def read_pkg(pkg, version):
    pkg = Path(pkg)
    if pkg.name != f'VCFG_v{version}.pkg' or not pkg.is_file() or not pkg.stat().st_size:
        raise ReleaseError(f'{pkg} is missing, empty or not VCFG_v{version}.pkg.')
    data = pkg.read_bytes()
    return data, hashlib.sha256(data).hexdigest()


def preview(root, pkg, out):
    version = read_version(root)
    tag, name = f'v{version}', Path(pkg).name
    data, sha256 = read_pkg(pkg, version)
    title, body = notes.render(root, version, sha256)
    base = f'https://github.com/{notes.REPO}/releases/'
    # The release id and the time do not exist before the release: 0 and none.
    payload = discord.build_payload({
        'id': 0, 'tag_name': tag, 'html_url': base + 'tag/' + tag, 'body': body,
        'prerelease': notes.version_kind(version) == 'beta',
        'assets': [{'name': name, 'browser_download_url': f'{base}download/{tag}/{name}'}]})
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'title.txt').write_text(title + '\n', encoding='utf-8', newline='\n')
    (out / 'body.md').write_text(body, encoding='utf-8', newline='\n')
    (out / 'discord.json').write_bytes(discord.encode(payload))
    report(f'Preview of {tag}: {title}\n\n`{name}`, {len(data)} bytes, sha256 `{sha256}`')


def publish(api, root, sha, pkg, wait=time.sleep):
    version = read_version(root)
    tag, beta, name = f'v{version}', notes.version_kind(version) == 'beta', Path(pkg).name
    gate(root, version)
    data, sha256 = read_pkg(pkg, version)
    title, body = notes.render(root, version, sha256)

    tag_commit = api.tag_commit(tag)
    if tag_commit:
        if tag_commit == sha and api.published_release(tag):
            report(f'{tag} is already published from this commit.')
            return
        raise ReleaseError(f'The tag {tag} appeared during this run and is not this release. Nothing was published.')
    drafts = api.drafts(tag)
    if any((draft.get('body') or '').strip() != DRAFT_MARKER for draft in drafts):
        raise ReleaseError(f'There is a draft release for {tag} made by hand. Publish or delete it, then run this again.')
    for draft in drafts:
        print(f'Deleting the unfinished draft {draft["id"]} of an earlier run.')
        api.call('DELETE', f'releases/{draft["id"]}')

    draft = api.call('POST', 'releases', {'tag_name': tag, 'target_commitish': sha, 'name': title,
                                          'body': DRAFT_MARKER, 'draft': True, 'prerelease': beta})
    api.upload_asset(draft['id'], name, data)
    for attempt in range(6):  # the digest may appear a moment after the upload
        assets = api.call('GET', f'releases/{draft["id"]}/assets') or []
        if assets and assets[0].get('state') == 'uploaded' and assets[0].get('digest'):
            break
        wait(2 ** attempt)
    found = [(asset['name'], asset['size'], asset.get('digest')) for asset in assets]
    if found != [(name, len(data), 'sha256:' + sha256)]:
        raise ReleaseError(f'The uploaded files are not the built PKG: {found}. The draft is not published.')

    api.call('PATCH', f'releases/{draft["id"]}', {
        'tag_name': tag, 'target_commitish': sha, 'name': title, 'body': body, 'draft': False, 'prerelease': beta,
        'make_latest': 'false' if beta else 'true'})
    for attempt in range(5):
        tag_commit = api.tag_commit(tag)
        if tag_commit:
            break
        wait(2 ** attempt)
    if tag_commit != sha:
        raise ReleaseError(f'{tag} is published but its tag points to {tag_commit}, not to {sha}. Check it by hand.')
    report(f'Published {title}\n\nhttps://github.com/{notes.REPO}/releases/tag/{tag}\n\n`{name}` sha256 `{sha256}`')


def plan(api, root, branch, sha, dry_run):
    version = read_version(root)
    tag = f'v{version}'
    commit = api.tag_commit(tag)
    released = bool(commit and api.published_release(tag))
    if dry_run:
        gate(root, version)
        try:
            action, reason = decide(root, branch, version, commit, released, sha)
            real = f'A real run here would do: {action}. {reason}'
        except ReleaseError as error:
            real = f'A real run here would fail: {error}'
        action = 'dry-run'
        report(f'Dry run for {tag}: builds everything, publishes nothing.\n\n{real}')
    else:
        action, reason = decide(root, branch, version, commit, released, sha)
        report(f'**{action}**: {reason}')
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as stream:
            stream.write(f'action={action}\nversion={version}\ntag={tag}\n')
    return action


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    for name, arguments in (('check', ['branch']), ('plan', ['branch', 'sha']), ('preview', ['pkg', 'out']),
                            ('publish', ['sha', 'pkg'])):
        command = commands.add_parser(name)
        for argument in arguments:
            command.add_argument(argument)
        if name == 'plan':
            command.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    api = GitHub(os.environ.get('GITHUB_REPOSITORY', notes.REPO), os.environ.get('GH_TOKEN', ''))
    try:
        if args.command == 'check':
            version = read_version(ROOT)
            action, reason = decide(ROOT, args.branch, version, api.tag_commit(f'v{version}'), False, '')
            report(f'After the merge into {args.branch}, **{action}**: {reason}')
        elif args.command == 'plan':
            plan(api, ROOT, args.branch, args.sha, args.dry_run)
        elif args.command == 'preview':
            preview(ROOT, args.pkg, args.out)
        else:
            publish(api, ROOT, args.sha, args.pkg)
    except (ReleaseError, notes.NotesError, ApiError) as error:
        report(f'**Failed**: {error}')
        sys.exit(1)


if __name__ == '__main__':
    main()
