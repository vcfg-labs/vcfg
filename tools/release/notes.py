"""Release notes of one version: the gate (what must exist before a release) and the rendered title and body.

Sources, all in docs/releases/v<version>/:
  CHANGELOG.<lang>.md   the full text. Required: English for a beta, all ten languages for a stable release
  RELEASE.md            optional: first line "# <release title>", then a shorter text for the release page
Without RELEASE.md the title is "VCFG v<version>" and the text is the English changelog.
"""
import re
from pathlib import Path

REPO = 'vcfg-labs/vcfg'
# Order and names of the links on the release page.
LANGUAGES = [('zh-CN', '中文'), ('hi', 'हिन्दी'), ('es', 'Español'), ('ar', 'العربية'), ('fr', 'Français'),
             ('bn', 'বাংলা'), ('pt-BR', 'Português'), ('ru', 'Русский'), ('id', 'Bahasa Indonesia')]
SHA_PLACEHOLDER = '{{PKG_SHA256}}'
PKG_VERSIONS = 'launcher/pkg_versions.txt'
# A translation that shares this part of the English lines is a copy, not a translation.
COPY_LIMIT = 0.5


class NotesError(Exception):
    pass


def version_kind(version):
    """'beta' for X.Y[.Z]-betaN / -rcN, 'stable' for X.Y[.Z], None for anything else."""
    match = re.fullmatch(r'[0-9]+\.[0-9]+(?:\.[0-9]+)?(-(?:beta|rc)[1-9][0-9]*)?', version)
    return None if not match else 'beta' if match.group(1) else 'stable'


def read(path):
    try:
        return path.read_text(encoding='utf-8-sig')
    except UnicodeDecodeError:
        raise NotesError(f'{path.name} is not valid UTF-8.') from None


def notes_dir(root, version):
    return Path(root) / 'docs' / 'releases' / f'v{version}'


def after_heading(text):
    """The text below the first '# ' heading (links to other languages may stand above it), or all of it."""
    return re.split(r'^# .*$', text, maxsplit=1, flags=re.M)[-1].strip()


def is_copy(english, other):
    def lines(text):
        return {line.strip() for line in after_heading(text).splitlines() if len(line.strip()) > 20}
    if after_heading(english).split() == after_heading(other).split():
        return True
    source = lines(english)
    return bool(source) and len(source & lines(other)) / len(source) >= COPY_LIMIT


def release_source(root, version):
    """(title, raw text) of the release page. Raises NotesError when the source is missing or malformed."""
    folder = notes_dir(root, version)
    path, where = folder / 'RELEASE.md', f'docs/releases/v{version}/RELEASE.md'
    title, text = f'VCFG v{version}' + (' (test version)' if version_kind(version) == 'beta' else ''), ''
    if path.is_file():
        first, _, text = read(path).strip().partition('\n')
        title, text = first[2:].strip() if first.startswith('# ') else '', text.strip()
        if not re.match(re.escape(f'VCFG v{version}') + r'(?![\w.-])', title):
            raise NotesError(f'{where}: the first line must be "# VCFG v{version} ...", the release title.')
    if not text:
        english = folder / 'CHANGELOG.en.md'
        where = f'docs/releases/v{version}/CHANGELOG.en.md'
        text = after_heading(read(english)) if english.is_file() else ''
    if not text:
        raise NotesError(f'v{version} has no text for the release page.')
    if re.search(r'(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])', text):
        raise NotesError(f'{where}: a SHA-256 cannot be right here, the PKG is built after this text. '
                         f'Write {SHA_PLACEHOLDER} in RELEASE.md instead.')
    if '{{' in text.replace(SHA_PLACEHOLDER, ''):
        raise NotesError(f'{where}: unknown placeholder, only {SHA_PLACEHOLDER} exists.')
    relative = re.search(r'\]\((?!https?://|mailto:|#)([^)]*)\)', text)
    if relative:
        raise NotesError(f'{where}: the link "{relative.group(1)}" is relative and does not work on a release page. '
                         'Use a full https:// link.')
    return title, text


def language_links(root, version):
    folder = notes_dir(root, version)
    # The tag, not a branch: it exists for a release made from any branch and its files never change.
    base = f'https://github.com/{REPO}/blob/v{version}/docs/releases/v{version}/CHANGELOG.'
    line = f'[Full English text]({base}en.md)'
    others = [f'[{name}]({base}{code}.md)' for code, name in LANGUAGES if (folder / f'CHANGELOG.{code}.md').is_file()]
    return line + (' · Other languages: ' + ' · '.join(others) if others else '')


def render(root, version, pkg_sha256):
    """(title, body) exactly as they go to GitHub."""
    title, text = release_source(root, version)
    return title, language_links(root, version) + '\n\n' + text.replace(SHA_PLACEHOLDER, pkg_sha256) + '\n'


def check_pkg_versions(root, version):
    path = Path(root) / PKG_VERSIONS
    if not path.is_file():
        return []
    rows = [line.split() for line in read(path).splitlines() if line.strip() and not line.startswith('#')]
    if any(len(row) != 2 or not re.fullmatch(r'[0-9]\.[0-9][0-9]', row[1]) for row in rows):
        return [f'{PKG_VERSIONS}: every line must be "<version> <D.DD>".']
    found = [index for index, row in enumerate(rows) if row[0] == version]
    if len(found) != 1:
        return [f'{PKG_VERSIONS} has {len(found)} lines for {version}, it needs one with the next number.']
    number = rows[found[0]][1]
    highest = max((row[1] for row in rows[:found[0]]), default='')
    if number <= highest:
        return [f'{PKG_VERSIONS}: {version} has {number}, it must be higher than {highest}. '
                'A console installs only a higher number over an older PKG.']
    return []


def check(root, version):
    """All reasons why this version cannot be released; empty when it can."""
    errors, texts = [], {}
    others = sorted(code for code, _ in LANGUAGES) if version_kind(version) == 'stable' else []
    for code in ['en'] + others:
        path = notes_dir(root, version) / f'CHANGELOG.{code}.md'
        where = f'docs/releases/v{version}/CHANGELOG.{code}.md'
        if not path.is_file():
            errors.append(f'{where} is missing.')
            continue
        try:
            text = read(path)
        except NotesError:
            errors.append(f'{where} is not valid UTF-8.')
            continue
        if not after_heading(text):
            errors.append(f'{where} is empty.')
        elif code != 'en' and 'en' in texts and is_copy(texts['en'], text):
            errors.append(f'{where} is the English text, not a translation.')
        texts[code] = text
    if not errors:
        try:
            release_source(root, version)
        except NotesError as error:
            errors.append(str(error))
    return errors + check_pkg_versions(root, version)
