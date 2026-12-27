"""The few GitHub REST calls of the release pipeline (standard library only)."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request


class ApiError(Exception):
    pass


class GitHub:
    def __init__(self, repo, token):
        self.repo = repo
        self.token = token

    def call(self, method, path, body=None, data=None, content_type='application/json',
             host='https://api.github.com'):
        """Parsed JSON of the answer; None for a GET that finds nothing. Only GET is retried."""
        if body is not None:
            data = json.dumps(body).encode('utf-8')
        headers = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28',
                   'User-Agent': 'VCFG-release-pipeline/1.0', 'Authorization': f'Bearer {self.token}'}
        if data is not None:
            headers['Content-Type'] = content_type
        what = f'GitHub API {method} {path.partition("?")[0]}'
        for attempt in range(4):
            request = urllib.request.Request(f'{host}/repos/{self.repo}/{path}', data=data, method=method,
                                             headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=300 if data else 30) as response:
                    text = response.read()
                return json.loads(text) if text else {}
            except urllib.error.HTTPError as error:
                if error.code == 404 and method == 'GET':
                    return None
                if method != 'GET' or error.code < 500 or attempt == 3:
                    detail = error.read(500).decode('utf-8', 'replace')
                    raise ApiError(f'{what} failed: HTTP {error.code} {detail}') from None
            except OSError as error:
                if method != 'GET' or attempt == 3:
                    raise ApiError(f'{what} failed: {type(error).__name__}') from None
            time.sleep(2 ** attempt)

    def tag_commit(self, tag):
        """The commit a tag points to, or None when there is no such tag."""
        ref = self.call('GET', 'git/ref/tags/' + urllib.parse.quote(tag, safe=''))
        if ref is None:
            return None
        target = ref['object']
        while target['type'] == 'tag':
            target = self.call('GET', 'git/tags/' + target['sha'])['object']
        return target['sha']

    def published_release(self, tag):
        return self.call('GET', 'releases/tags/' + urllib.parse.quote(tag, safe=''))

    def drafts(self, tag):
        """Draft releases for a tag. GitHub lists drafts only to a token that can write contents."""
        found, page = [], 1
        while True:
            releases = self.call('GET', f'releases?per_page=100&page={page}') or []
            found += [item for item in releases if item['draft'] and item['tag_name'] == tag]
            if len(releases) < 100:
                return found
            page += 1

    def upload_asset(self, release_id, name, data):
        return self.call('POST', f'releases/{release_id}/assets?name=' + urllib.parse.quote(name), data=data,
                         content_type='application/octet-stream', host='https://uploads.github.com')
