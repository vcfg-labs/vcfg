#!/usr/bin/env python3
"""Tests of the release pipeline. No network: GitHub and Discord are replaced by small fakes."""
import contextlib
import hashlib
import io
import json
import os
import re
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import discord
import notes
import release

ROOT = Path(__file__).resolve().parents[2]
SHA, OLD = 'a' * 40, 'b' * 40
HOOK = 'https://discord.com/api/webhooks/1/not-a-real-hook'
ENGLISH = '# VCFG {v}\n\n## New\n- Frames are generated with less delay than before.\n- The menu opens faster.\n'


class FakeGitHub:
    """Keeps releases, tags and statuses, and does with them what the real API does."""

    def __init__(self):
        self.releases, self.tags, self.statuses, self.log = [], {}, [], []
        self.fail_on = None
        self.digest = None

    def call(self, method, path, body=None):
        self.log.append((method, path))
        if self.fail_on == method:
            raise release.ApiError(f'{method} failed')
        if path.startswith('statuses/'):
            self.statuses.insert(0, dict(body))
        elif path.startswith('commits/'):
            return self.statuses
        elif method == 'POST':
            self.releases.append({'id': len(self.log), 'assets': [], **body})
            return self.releases[-1]
        else:
            found = next(item for item in self.releases if str(item['id']) == path.split('/')[1])
            if method == 'GET':
                return found['assets']
            if method == 'DELETE':
                self.releases.remove(found)
            else:
                found.update(body)
                self.tags.setdefault(found['tag_name'], found['target_commitish'])
        return {}

    def tag_commit(self, tag):
        return self.tags.get(tag)

    def published_release(self, tag):
        return next((item for item in self.releases if item['tag_name'] == tag and not item['draft']), None)

    def drafts(self, tag):
        return [item for item in self.releases if item['tag_name'] == tag and item['draft']]

    def upload_asset(self, release_id, name, data):
        digest = self.digest or 'sha256:' + hashlib.sha256(data).hexdigest()
        item = next(item for item in self.releases if item['id'] == release_id)
        item['assets'].append({'name': name, 'size': len(data), 'digest': digest, 'state': 'uploaded'})


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for patch in (mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO())):
            patch.__enter__()
            self.addCleanup(patch.__exit__, None, None, None)
        os.environ.pop('GITHUB_STEP_SUMMARY', None)
        os.environ.pop('GITHUB_OUTPUT', None)

    def write(self, path, text):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def tree(self, version, languages=('en',)):
        self.write('VERSION', version + '\n')
        for code in languages:
            text = ENGLISH.format(v=version) if code == 'en' else f'# VCFG {version}\n\n- Text in {code}, translated.\n'
            self.write(f'docs/releases/v{version}/CHANGELOG.{code}.md', text)
        return self.write(f'out/VCFG_v{version}.pkg', 'pkg')

    def all_languages(self):
        return ['en'] + [code for code, _ in notes.LANGUAGES]

    def decide(self, branch, version, tag=None, released=False):
        return release.decide(self.root, branch, version, tag, released, SHA)[0]

    def assertRefused(self, text, branch, version):
        with self.assertRaisesRegex(release.ReleaseError, text):
            self.decide(branch, version)


class Gate(Case):
    def test_complete_versions_are_released(self):
        self.tree('2.39-beta1')
        self.assertEqual(self.decide('stable', '2.39-beta1'), 'release')
        self.tree('2.39', self.all_languages())
        self.assertEqual(self.decide('main', '2.39'), 'release')

    def test_missing_or_empty_changelog(self):
        self.tree('2.39-rc1', languages=())
        self.assertRefused(r'CHANGELOG\.en\.md is missing', 'stable', '2.39-rc1')
        self.write('docs/releases/v2.39-rc1/CHANGELOG.en.md', '# VCFG 2.39-rc1\n\n')
        self.assertRefused(r'CHANGELOG\.en\.md is empty', 'stable', '2.39-rc1')

    def test_ten_languages_and_each_one_is_required(self):
        self.assertEqual(sorted(self.all_languages()),
                         ['ar', 'bn', 'en', 'es', 'fr', 'hi', 'id', 'pt-BR', 'ru', 'zh-CN'])
        for code in self.all_languages():
            self.tree('2.39', self.all_languages())
            (self.root / f'docs/releases/v2.39/CHANGELOG.{code}.md').unlink()
            self.assertRefused(rf'CHANGELOG\.{code}\.md is missing', 'main', '2.39')

    def test_copied_english_file(self):
        self.tree('2.39', self.all_languages())
        for copy in (ENGLISH.format(v='2.39'), ENGLISH.format(v='2.39').replace('# VCFG 2.39', '# VCFG 2.39 FR'),
                     ENGLISH.format(v='2.39') + '\nUn mot.\n'):
            self.write('docs/releases/v2.39/CHANGELOG.fr.md', copy)
            self.assertRefused(r'CHANGELOG\.fr\.md is the English text', 'main', '2.39')

    def test_wrong_version_kind(self):
        self.tree('2.39', self.all_languages())
        self.assertRefused('stable releases only', 'stable', '2.39')
        self.assertEqual(self.decide('main', '2.39-beta1'), 'nothing')
        self.assertRefused('main and stable only', 'feature/x', '2.39')
        for bad in ('2.39-beta', '2.39-alpha1', 'v2.39', '2', '2.39-beta1\nx=y', '2.39;ls', ''):
            self.assertIsNone(notes.version_kind(bad), bad)
        self.write('VERSION', '2.39-alpha1')
        with self.assertRaises(release.ReleaseError):
            release.read_version(self.root)

    def test_existing_tag_releases_nothing_and_needs_no_changelog(self):
        self.assertEqual(self.decide('main', '2.39', OLD, True), 'nothing')
        self.assertEqual(self.decide('stable', '2.39-beta1', OLD, True), 'nothing')
        self.assertEqual(self.decide('stable', '2.39', OLD, True), 'nothing')
        self.assertEqual(self.decide('main', '2.39', SHA, False), 'nothing')

    def test_rerun_on_the_released_commit_only_announces(self):
        self.assertEqual(self.decide('main', '2.39', SHA, True), 'announce')

    def test_pkg_versions(self):
        for rows, error in (('2.39-beta1 2.40\n', None), ('# note\n2.38 2.39\n2.39-beta1 2.40\n', None),
                            ('2.38 2.39\n', 'has 0 lines'), ('2.38 2.40\n2.39-beta1 2.40\n', 'must be higher'),
                            ('2.39-beta1 2.4\n', 'every line'), ('2.39-beta1 2.40\n2.39-beta1 2.41\n', 'has 2 lines')):
            self.tree('2.39-beta1')
            self.write('launcher/pkg_versions.txt', rows)
            if error:
                self.assertRefused(error, 'stable', '2.39-beta1')
            else:
                self.assertEqual(self.decide('stable', '2.39-beta1'), 'release')


class Render(Case):
    def test_without_release_md(self):
        self.tree('2.39-beta1')
        title, body = notes.render(self.root, '2.39-beta1', 'x')
        self.assertEqual(title, 'VCFG v2.39-beta1 (test version)')
        link = 'https://github.com/vcfg-labs/vcfg/blob/v2.39-beta1/docs/releases/v2.39-beta1/CHANGELOG.en.md'
        self.assertEqual(body, f'[Full English text]({link})\n\n' + ENGLISH.split('\n\n', 1)[1])

    def test_links_only_for_existing_files(self):
        self.tree('2.39', ['en', 'ru', 'zh-CN'])
        body = notes.render(self.root, '2.39', 'x')[1]
        self.assertEqual(re.findall(r'CHANGELOG\.([\w-]+)\.md', body), ['en', 'zh-CN', 'ru'])
        self.assertNotIn('/blob/main/', body)

    def test_release_md(self):
        self.tree('2.39')
        self.write('docs/releases/v2.39/RELEASE.md', '# VCFG v2.39 — fast\n\nShort. `{{PKG_SHA256}}`\n')
        title, body = notes.render(self.root, '2.39', 'abc')
        self.assertEqual((title, body.split('\n\n', 1)[1]), ('VCFG v2.39 — fast', 'Short. `abc`\n'))
        self.write('docs/releases/v2.39/RELEASE.md', '# VCFG v2.39: only a title\n')
        self.assertIn('The menu opens faster.', notes.render(self.root, '2.39', 'x')[1])

    def test_bad_release_md(self):
        self.tree('2.39')
        for text, error in (('No title\n', 'first line'), ('# VCFG v2.39-beta1\n\nText', 'first line'),
                            ('# VCFG v2.39\n\n' + 'c' * 64, 'SHA-256'), ('# VCFG v2.39\n\n{{OTHER}}', 'placeholder'),
                            ('# VCFG v2.39\n\n[x](../y.md)', 'relative')):
            self.write('docs/releases/v2.39/RELEASE.md', text)
            with self.assertRaisesRegex(notes.NotesError, error):
                notes.render(self.root, '2.39', 'x')

    def test_preview_writes_what_would_be_published(self):
        pkg = self.tree('2.39-beta1')
        release.preview(self.root, pkg, self.root / 'preview')
        payload = json.loads((self.root / 'preview/discord.json').read_text(encoding='utf-8'))
        self.assertEqual(payload['embeds'][0]['title'], 'VCFG v2.39-beta1 - Pre-release')
        self.assertIn('/v2.39-beta1/VCFG_v2.39-beta1.pkg', payload['embeds'][0]['fields'][1]['value'])


class Publish(Case):
    def setUp(self):
        super().setUp()
        self.api = FakeGitHub()
        self.pkg = self.tree('2.39-beta1')

    def publish(self):
        release.publish(self.api, self.root, SHA, self.pkg, wait=lambda seconds: None)

    def test_beta_and_stable(self):
        self.publish()
        self.pkg = self.tree('2.39', self.all_languages())
        self.publish()
        beta, stable = self.api.releases
        self.assertEqual((beta['prerelease'], beta['make_latest'], beta['draft']), (True, 'false', False))
        self.assertEqual((stable['prerelease'], stable['make_latest'], stable['draft']), (False, 'true', False))
        self.assertEqual(self.api.tags, {'v2.39-beta1': SHA, 'v2.39': SHA})
        self.assertNotIn(release.DRAFT_MARKER, beta['body'] + stable['body'])

    def test_wrong_upload_is_not_published(self):
        self.api.digest = 'sha256:0'
        with self.assertRaisesRegex(release.ReleaseError, 'not the built PKG'):
            self.publish()
        self.assertEqual((self.api.tags, self.api.releases[0]['draft']), ({}, True))

    def test_rerun_after_a_failure_leaves_one_release(self):
        self.api.fail_on = 'PATCH'
        with self.assertRaises(release.ApiError):
            self.publish()
        self.assertEqual(self.api.tags, {})
        self.api.fail_on = None
        self.publish()
        self.publish()
        self.assertEqual([item['draft'] for item in self.api.releases], [False])

    def test_draft_made_by_hand_is_kept(self):
        self.api.releases = [{'id': 7, 'tag_name': 'v2.39-beta1', 'draft': True, 'body': 'My notes'}]
        with self.assertRaisesRegex(release.ReleaseError, 'made by hand'):
            self.publish()
        self.assertEqual([item['id'] for item in self.api.releases], [7])

    def test_tag_that_appears_during_the_run(self):
        self.api.tags['v2.39-beta1'] = OLD
        with self.assertRaisesRegex(release.ReleaseError, 'appeared during this run'):
            self.publish()
        self.assertEqual(self.api.releases, [])

    def test_newest_push_releases_when_the_older_run_was_dropped(self):
        # The run of OLD never started or left a draft; the run of SHA knows nothing about it.
        self.api.releases = [{'id': 7, 'tag_name': 'v2.39-beta1', 'draft': True, 'target_commitish': OLD,
                              'body': release.DRAFT_MARKER}]
        self.assertEqual(release.plan(self.api, self.root, 'stable', SHA, False), 'release')
        self.publish()
        self.assertEqual(self.api.tags, {'v2.39-beta1': SHA})

    def test_dry_run_writes_nothing_to_github(self):
        self.assertEqual(release.plan(self.api, self.root, 'feature/x', SHA, True), 'dry-run')
        self.assertEqual(self.api.log, [])


class Announce(Case):
    def setUp(self):
        super().setUp()
        self.api = FakeGitHub()
        self.api.tags['v2.39'] = SHA
        self.api.releases = [{'id': 5, 'tag_name': 'v2.39', 'draft': False, 'body': 'Notes', 'assets': [],
                              'html_url': 'https://github.com/vcfg-labs/vcfg/releases/tag/v2.39'}]
        self.sent = []

    def announce(self, error=None):
        def send(webhook, data):
            self.sent.append(data)
            if error:
                raise error
            return '1'
        discord.announce(self.api, 'v2.39', HOOK, send=send, wait=lambda seconds: None)

    def test_posts_once(self):
        self.announce()
        self.announce()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual([item['state'] for item in self.api.statuses], ['success', 'pending'])

    def test_refused_post_can_be_repeated(self):
        with self.assertRaises(SystemExit):
            self.announce(discord.Rejected('no'))
        self.announce()
        self.assertEqual(len(self.sent), 2)

    def test_unknown_result_stops(self):
        for _ in range(2):
            with self.assertRaisesRegex(SystemExit, 'unknown result'):
                self.announce(discord.Unknown('lost'))
        self.assertEqual(len(self.sent), 1)

    def test_no_status_no_post(self):
        self.api.fail_on = 'POST'
        with self.assertRaises(release.ApiError):
            self.announce()
        self.assertEqual(self.sent, [])

    def test_errors_do_not_show_the_webhook(self):
        def http(code):
            return urllib.error.HTTPError(HOOK, code, HOOK, {}, io.BytesIO(b'{}'))
        for raised, kind in ((http(400), discord.Rejected), (http(502), discord.Unknown),
                             (urllib.error.URLError(HOOK), discord.Unknown), (ValueError(HOOK), discord.Unknown)):
            with mock.patch('urllib.request.urlopen', side_effect=raised), self.assertRaises(kind) as caught:
                discord.post(HOOK, b'')
            self.assertNotIn('webhooks', str(caught.exception))
        with self.assertRaises(SystemExit) as caught:
            discord.check_webhook('https://example.com/api/webhooks/1/abc')
        self.assertNotIn('example.com', str(caught.exception))


class Workflows(unittest.TestCase):
    """The bot must never become a contributor: no commit, no push, no branch change, no co-author line."""

    def test_nothing_commits_or_pushes(self):
        files = [path for path in (ROOT / 'tools/release').glob('*.py') if path.name != 'test_release.py']
        files += (ROOT / '.github/workflows').glob('*.y*ml')
        self.assertGreaterEqual(len(files), 7)
        forbidden = re.compile(
            r'git\s+(-\S+\s+\S+\s+)*(commit|push|merge|rebase|cherry-pick|am|tag)\b|git/(commits|trees|blobs)|git/refs|'
            r'contents/|/merges|\bpulls\b|co-authored-by|user\.(name|email)|graphql|createCommit|'
            r'generate_release_notes|generate-notes|gh\s+(pr|api|release|repo)\b|pull-requests:\s*write|write-all', re.I)
        for path in files:
            found = forbidden.search(path.read_text(encoding='utf-8'))
            self.assertIsNone(found, f'{path.name}: {found and found.group()}')

    def test_rights_and_pins(self):
        texts = {path.name: path.read_text(encoding='utf-8') for path in (ROOT / '.github/workflows').glob('*.y*ml')}
        self.assertEqual({name: text.count('contents: write') for name, text in texts.items() if 'contents: write' in text},
                         {'release.yml': 1})
        for name, text in texts.items():
            self.assertNotIn('pull_request_target', text, name)
            for used in re.findall(r'^\s*(?:- )?uses:\s*(\S+)', text, re.M):
                self.assertRegex(used, r'^(\./|actions/[\w-]+@[0-9a-f]{40}$)', name)
        self.assertNotIn('secrets.', texts['release-check.yml'])


if __name__ == '__main__':
    unittest.main()
