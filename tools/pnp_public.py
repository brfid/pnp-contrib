"""Read-only access to the P vs NP public desk and proof repository."""

from collections import defaultdict
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlencode

REPO = 'open-goat/pequalnp-proofs'
GITHUB = 'https://github.com/' + REPO
DESK = 'https://pequalnp.com/desk/'
OUTSIDE = 'lean/PEqualNP/Outside'
UNIT = re.compile(r'L-[a-z]+-[0-9]+')
DESK_LOCK = threading.Lock()
last_desk_request = 0.0


def command(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=90,
                            env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GIT_NO_LAZY_FETCH': '1'})
    if result.returncode:
        raise ValueError((result.stderr.strip() or f'{args[0]} exited {result.returncode}')[:400])
    return result.stdout


def desk_url(endpoint, unit=None):
    return DESK + endpoint + ('?' + urlencode({'gap': unit}) if unit else '')


def get_desk(endpoint, unit=None):
    global last_desk_request
    url = desk_url(endpoint, unit)
    with DESK_LOCK:
        time.sleep(max(0, last_desk_request + 3.1 - time.monotonic()))
        last_desk_request = time.monotonic()
        response = command('curl', '-q', '-sS', '--max-time', '30', '-w', '\n%{http_code}', url)
    body, status = response.rsplit('\n', 1)
    if status not in ('200', '410'):
        raise ValueError(f'{url} HTTP {status}')
    value = json.loads(body)
    if not isinstance(value, dict):
        raise ValueError(f'Unexpected {endpoint} response')
    return value


def github_api(*args):
    return json.loads(command('gh', 'api', '--hostname', 'github.com', *args))


def graphql(query):
    data = github_api('graphql', '-f', 'query=' + query)
    if data.get('errors') or not data.get('data'):
        raise ValueError('Incomplete GitHub GraphQL response')
    return data['data']


def main_tree(git_dir, *, local_checkout=None):
    """Inspect every filename at the public main revision, including all value suffixes."""
    data = graphql('{repository(owner:"open-goat",name:"pequalnp-proofs"){ref(qualifiedName:"refs/heads/main"){target{oid}}}}')
    sha = data['repository']['ref']['target']['oid']
    if not re.fullmatch(r'[0-9a-f]{40}', sha):
        raise ValueError('Invalid upstream main commit')
    tree = ('ls-tree', '--name-only', sha + ':' + OUTSIDE)

    def names_at(*location):
        names = command('git', *location, *tree).splitlines()
        if not any(name.endswith('.lean') for name in names):
            raise ValueError('Empty upstream Lean directory')
        return sha, names

    if git_dir:
        return names_at('--git-dir=' + str(git_dir))
    if local_checkout:
        try:
            return names_at('-C', str(local_checkout))
        except ValueError:
            pass  # The local store can lag the public main revision.
    with tempfile.TemporaryDirectory(prefix='pequalnp-preflight-') as directory:
        location = '--git-dir=' + directory
        command('git', 'init', '--quiet', '--bare', directory)
        command('git', location, '-c', 'protocol.version=2', 'fetch', '--quiet', '--depth=1',
                '--filter=blob:none', '--no-tags', GITHUB + '.git', sha)
        return names_at(location)


def changed_paths(numbers, expected_heads=None):
    """Read each pull request's current changed-file list in batches."""
    result = {number: {} for number in numbers}
    problems = {}
    cursors = {number: None for number in numbers}
    seen = {number: set() for number in numbers}
    while cursors:
        batch = list(cursors.items())[:16]
        fields = []
        for number, cursor in batch:
            after = ',after:' + json.dumps(cursor) if cursor else ''
            fields.append(f'p{number}:pullRequest(number:{number})' + '{changedFiles headRefOid ' + f'files(first:100{after})' + '{nodes{path changeType} pageInfo{hasNextPage endCursor}}}')
        try:
            data = graphql('{repository(owner:"open-goat",name:"pequalnp-proofs"){' + ' '.join(fields) + '}}')['repository']
        except Exception as exc:
            data = {}
            problems.update({number: str(exc) for number, _ in batch})
        for number, cursor in batch:
            try:
                item = data['p' + str(number)]
                if expected_heads and number in expected_heads and item['headRefOid'] != expected_heads[number]:
                    result[number].clear()
                    raise ValueError('PR head changed during lookup')
                for entry in item['files']['nodes']:
                    if not isinstance(entry.get('path'), str) or not isinstance(entry.get('changeType'), str):
                        raise ValueError('Missing changed file metadata')
                    result[number][entry['path']] = entry['changeType']
                page = item['files']['pageInfo']
                if page['hasNextPage']:
                    if not page['endCursor'] or page['endCursor'] in seen[number]:
                        raise ValueError('Invalid file-list cursor')
                    seen[number].add(page['endCursor'])
                    cursors[number] = page['endCursor']
                else:
                    if len(result[number]) != item['changedFiles']:
                        problems[number] = 'Incomplete PR file list'
                    del cursors[number]
            except Exception as exc:
                problems.setdefault(number, str(exc))
                cursors.pop(number, None)
    return result, problems


def related(record):
    if not isinstance(record, dict):
        return set()
    found = set()
    for key in ('twin_of', 'twin', 'paired_with', 'paired_unit', 'paired_gap'):
        value = record.get(key)
        if isinstance(value, dict):
            value = value.get('id') or value.get('gap')
        if isinstance(value, str) and UNIT.fullmatch(value):
            found.add(value)
    return found


def board_pairs(rows):
    """Index explicit desk pairs in both directions, including inactive units."""
    pairs = defaultdict(set)
    for unit, row in rows.items():
        for pair in related(row) - {unit}:
            pairs[unit].add(pair)
            pairs[pair].add(unit)
    return pairs
