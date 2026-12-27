#!/usr/bin/env python3
"""Announces one published GitHub release on Discord, at most once.

  discord.py <tag>      env: DISCORD_RELEASE_WEBHOOK, GH_TOKEN (contents: read, statuses: write), GITHUB_REPOSITORY

A commit status "discord/<tag>" on the released commit records the announcement: pending before the post, success after
it, failure when Discord refused it. A second run, or a second event for the same release, reads it and does not post.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from github_api import ApiError, GitHub


class Rejected(Exception):
    """Discord did not take the message, so it is safe to send it again."""


class Unknown(Exception):
    """The message may or may not be in the channel."""


def build_payload(release):
    url = str(release.get('html_url', ''))
    if not url.startswith('https://github.com/vcfg-labs/vcfg/releases/tag/'):
        sys.exit('Unexpected release URL; refusing to publish.')
    tag = str(release.get('tag_name') or 'New version')
    kind = 'Pre-release' if release.get('prerelease') else 'Release'
    title = ('VCFG ' + tag + ' - ' + kind)[:256]
    notes = str(release.get('body') or '').strip()
    if not notes:
        notes = 'See the release page for details and installation instructions.'
    if len(notes) > 3400:
        notes = notes[:3300].rstrip() + '\n\n[Read the full changelog](' + url + ')'
    description = '**What\'s new**\n' + notes
    fields = [{'name': 'Download', 'value': '[Open release and download the files](' + url + ')'}]
    packages = [asset for asset in release.get('assets', [])
                if str(asset.get('name', '')).lower().endswith('.pkg')]
    if packages:
        package_url = str(packages[0].get('browser_download_url', ''))
        if package_url.startswith('https://github.com/vcfg-labs/vcfg/releases/download/'):
            fields.append({'name': 'Installer', 'value': '[Download PKG](' + package_url + ')'})
    payload = {
        'username': 'VCFG Releases',
        'allowed_mentions': {'parse': []},
        'embeds': [{
            'title': title,
            'url': url,
            'description': description,
            'color': 0xF1CE4B,
            'fields': fields,
            'footer': {'text': 'vcfg-labs/vcfg | Release ' + str(release['id'])},
        }],
    }
    if release.get('published_at'):
        payload['embeds'][0]['timestamp'] = release['published_at']
    return payload


def encode(payload):
    return json.dumps(payload, ensure_ascii=False).encode('utf-8')


def check_webhook(webhook):
    parsed = urllib.parse.urlsplit(webhook)
    if (parsed.scheme != 'https' or parsed.netloc != 'discord.com'
            or not re.fullmatch(r'/api/webhooks/[0-9]+/[A-Za-z0-9_-]+', parsed.path)
            or parsed.query or parsed.fragment):
        sys.exit('DISCORD_RELEASE_WEBHOOK is missing or invalid. Configure the repository Actions secret.')


def post(webhook, data):
    """The Discord message id. Never puts the request, the secret URL, headers or a traceback into an error."""
    for attempt in range(5):
        request = urllib.request.Request(
            webhook + '?wait=true', data=data, method='POST',
            headers={'Content-Type': 'application/json', 'User-Agent': 'VCFG-release-notifier/1.0'})
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                return str(json.load(response)['id'])
        except urllib.error.HTTPError as error:
            if error.code == 429 and attempt < 4:
                try:
                    delay = float(json.load(error).get('retry_after', 1))
                except (ValueError, TypeError):
                    raise Rejected('Discord rate limit response could not be read.') from None
                if delay > 30:
                    raise Rejected('Discord rate limit is too long; retry the workflow later.') from None
                time.sleep(max(delay, 0.25))
                continue
            kind = Unknown if error.code >= 500 else Rejected
            raise kind('Discord rejected the announcement (HTTP ' + str(error.code) + ').') from None
        except Exception:  # sent, but no readable answer: whatever the reason, the message may be in the channel
            raise Unknown('Discord delivery failed.') from None
    raise Rejected('Discord rate limit retry budget exhausted.')


def announce(api, tag, webhook, send=post, wait=time.sleep):
    check_webhook(webhook)
    for attempt in range(5):  # a release published a second ago may not be readable yet
        release = api.published_release(tag)
        if release:
            break
        wait(2 ** attempt)
    else:
        sys.exit('There is no published release for ' + tag + '.')
    commit = api.tag_commit(tag)
    if not commit:
        sys.exit('The tag ' + tag + ' cannot be read. Nothing was sent.')
    context = 'discord/' + tag

    def record(state, text):
        api.call('POST', 'statuses/' + commit, {'state': state, 'context': context, 'description': text})

    statuses = api.call('GET', f'commits/{commit}/statuses?per_page=100') or []  # newest first
    state = next((item['state'] for item in statuses if item['context'] == context), None)
    if state == 'success':
        print(tag + ' is already announced on Discord; nothing to do.')
        return
    unknown = ('Look for ' + tag + ' in the Discord channel, then follow "The announcement has an unknown result" '
               'in docs/RELEASING.md.')
    if state == 'pending':
        sys.exit('An earlier announcement started and its result is unknown. ' + unknown)
    data = encode(build_payload(release))
    record('pending', 'Announcing on Discord')
    try:
        message = send(webhook, data)
    except Rejected as error:
        record('failure', 'Discord refused the announcement')
        sys.exit(str(error))
    except Unknown as error:
        sys.exit(str(error) + ' ' + unknown)
    print('Discord release announcement published. Message ID: ' + message)
    record('success', 'Announced on Discord')


if __name__ == '__main__':
    if len(sys.argv) != 2 or not sys.argv[1]:
        sys.exit(__doc__)
    try:
        announce(GitHub(os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN']), sys.argv[1],
                 os.environ.get('DISCORD_RELEASE_WEBHOOK', '').strip())
    except ApiError as api_error:
        sys.exit(str(api_error))
