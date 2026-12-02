#!/usr/bin/env python3
"""Check public desk and proof history. Requires curl, git, and authenticated gh."""
import argparse
import concurrent.futures
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re

from pnp_public import (
    GITHUB, OUTSIDE, REPO, UNIT, board_pairs, changed_paths, desk_url, get_desk, github_api, graphql, main_tree, related,
)

PROJECT_CHECKER = re.compile(r'pequalnp-(?:intake|lander)(?:-[0-9]+)?\[bot\]')
VERDICT = re.compile(r'^\s*\*\*(ACCEPTED|REJECTED|FAILED|FAULT)(?:\s*\(checker exit\s+(\d+)\))?\*\*\s*$', re.I | re.M)
CHECKED_COMMIT = re.compile(r'^Checked on the base repository at commit `([0-9a-f]{10,40})`\.$', re.M)
VALUE_SUFFIX = re.compile(r'__k(0|[1-9][0-9]{0,3})\.lean$')
PR_FIELDS = 'number title state url headRefName headRefOid'
DEFAULT_PROOFS = Path(__file__).resolve().parents[1] / '.local' / 'pequalnp-proofs'
PAIR_WAIT_REASONS = {'twin_primary_open', 'refutation_waits'}


def prior_prs(units, errors):
    """Page title search and the repository's direct head-ref filter independently."""
    hits = {u: {} for u in units}
    pending = {(u, method): None for u in units for method in ('head', 'title')}
    seen = {key: set() for key in pending}
    while pending:
        batch = list(pending.items())[:16]
        repo_fields, searches = [], []
        for i, ((unit, method), cursor) in enumerate(batch):
            after = ',after:' + json.dumps(cursor) if cursor else ''
            page = 'pageInfo{hasNextPage endCursor} nodes{... on PullRequest{' + PR_FIELDS + '}}'
            if method == 'head':
                repo_fields.append(f'p{i}:pullRequests(first:100,states:[OPEN,CLOSED,MERGED],headRefName:{json.dumps(unit)}{after})' + '{' + page + '}')
            else:
                term = f'repo:{REPO} is:pr in:title "{unit}"'
                searches.append(f'p{i}:search(type:ISSUE,first:100,query:{json.dumps(term)}{after})' + '{issueCount ' + page + '}')
        query = '{' + ('repository(owner:"open-goat",name:"pequalnp-proofs"){' + ' '.join(repo_fields) + '}' if repo_fields else '') + ' '.join(searches) + '}'
        try:
            data = graphql(query)
        except Exception as exc:
            for (unit, method), _ in batch:
                errors[unit].append(f'{method} PR lookup: {exc}')
                del pending[unit, method]
            continue
        for i, ((unit, method), cursor) in enumerate(batch):
            key = (unit, method)
            try:
                page = (data['repository'] if method == 'head' else data)['p' + str(i)]
                if page.get('issueCount', 0) > 1000 and cursor is None:
                    errors[unit].append('GitHub title search exceeds its 1,000-result limit')
                token = re.compile(r'(?<!\w)' + re.escape(unit) + r'(?!\w)', re.I)
                for pr in page['nodes']:
                    if (not pr or type(pr.get('number')) is not int or pr['number'] < 1
                            or pr.get('state') not in ('OPEN', 'CLOSED', 'MERGED')
                            or any(not isinstance(pr.get(key), str) for key in ('title', 'headRefName', 'url'))):
                        raise ValueError('Missing pull request metadata')
                    matches = pr['headRefName'] == unit if method == 'head' else bool(token.search(pr['title']))
                    if matches:
                        record = hits[unit].setdefault(pr['number'], dict(pr, evidence=[]))
                        if method not in record['evidence']:
                            record['evidence'].append(method)
                page_info = page['pageInfo']
                if page_info['hasNextPage']:
                    next_cursor = page_info['endCursor']
                    if not next_cursor or next_cursor in seen[key]:
                        raise ValueError('Invalid pagination cursor')
                    seen[key].add(next_cursor)
                    pending[key] = next_cursor
                else:
                    del pending[key]
            except Exception as exc:
                errors[unit].append(f'{method} PR lookup: {exc}')
                pending.pop(key, None)
    return hits


def theorem_filename(unit, name, declared_path=None, kind=None):
    stem = unit.replace('-', '_')
    if kind != 'value' and (
        name == stem + '.lean'
        or (name.endswith('.lean') and declared_path == f'{OUTSIDE}/{name}')
    ):
        return True
    return (
        kind in (None, 'value')
        and name.startswith('V_' + stem[2:] + '__k')
        and bool(VALUE_SUFFIX.fullmatch(name[len(stem) :]))
    )


def checker_history(number):
    pages = github_api('--paginate', '--slurp', f'repos/{REPO}/issues/{number}/comments?per_page=100')
    if not isinstance(pages, list) or any(not isinstance(page, list) for page in pages):
        raise ValueError('Invalid checker comment history')
    history = []
    for page in pages:
        for comment in page:
            user = comment['user']
            if user['type'] != 'Bot' or not PROJECT_CHECKER.fullmatch(user['login']):
                continue
            body = comment['body']
            revision = CHECKED_COMMIT.search(body)
            for verdict, status in VERDICT.findall(body):
                history.append({
                    'result': verdict.upper(), 'exit': int(status) if status else None,
                    'checked_commit': revision.group(1) if revision else None,
                    'at': comment['created_at'], 'author': user['login'], 'url': comment['html_url'],
                })
    return sorted(history, key=lambda item: item['at'])


def record_checker_history(pr, checks):
    """Keep earlier acceptances visible when the PR's current head has changed."""
    pr['checker_history'] = checks
    pr['latest_checker'] = checks[-1] if checks else None
    head = pr.get('headRefOid') or ''
    latest_at_head = None
    accepted_at_head = False
    accepted_elsewhere = False
    for check in checks:
        revision = check.get('checked_commit')
        accepted = check['result'] == 'ACCEPTED' and check['exit'] in (None, 0)
        if revision and head.startswith(revision):
            latest_at_head = check
            accepted_at_head |= accepted
        elif accepted:
            accepted_elsewhere = True
    pr['latest_checker_at_head'] = latest_at_head
    pr['checker_accepted'] = accepted_at_head
    pr['checker_accepted_at_unverified_revision'] = accepted_elsewhere


def desk_pr_numbers(row):
    numbers = row.get('pr_numbers', [])
    if not isinstance(numbers, list):
        raise ValueError('Invalid PR number list')
    if any(not re.fullmatch(r'[1-9][0-9]*', str(number)) for number in numbers):
        raise ValueError('Invalid PR number')
    return list(dict.fromkeys(map(int, numbers)))


def holder_count(board, row, step):
    holders = board.get('holders') if board else []
    counts = [board.get('held')] if board else []
    counts.extend(record[key] for record, key in ((row, 'holders_now'), (step, 'holders')) if key in record)
    if not isinstance(holders, list) or any(type(count) is not int or count < 0 for count in counts):
        raise ValueError('Missing or invalid desk holder metadata')
    count = max([len(holders), *counts])
    if row.get('held_now') is True and count == 0:
        raise ValueError('Desk row reports a holder without a holder count')
    return count if board or counts else None


def pair_caution(unit, pair):
    status = pair['status']
    if status in ('already filed', 'previously accepted') or pair['holder_count']:
        reason = 'Paired unit has a proof filing or a holder. Check the paired statement.'
    elif pair['errors'] or pair['closed_filing_uncertain']:
        reason = 'Paired unit needs review. Check its statement and desk status.'
    elif pair['reason'] in PAIR_WAIT_REASONS or pair['set_aside']:
        return None
    elif status in ('unknown', 'occupied'):
        reason = 'Paired unit needs review. Check its statement and desk status.'
    else:
        return None
    return {'unit': unit, 'reason': reason, 'step': pair['step']}


def run(requested, git_dir):
    errors, rows, steps, metadata = {}, {}, {}, {}
    try:
        board = get_desk('board')
        board_rows = {r['id']: r for r in board['gaps']}
        if not board_rows:
            raise ValueError('Empty desk board')
        board_error = None
    except Exception as exc:
        board_rows, board_error = {}, str(exc)
    board_links = board_pairs(board_rows)
    pairs = {unit: board_links[unit] for unit in requested}
    units = list(requested)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        # Reuse the local proofs checkout when it already has upstream main; otherwise fetch it.
        local = Path(os.environ.get('PNP_PROOFS_DIR') or DEFAULT_PROOFS)
        tree = pool.submit(main_tree, git_dir, local_checkout=local if local.is_dir() else None)
        def fetch_round(group):
            todo = {(u, endpoint): pool.submit(get_desk, endpoint, u) for u in group for endpoint in ('row', 'step')}
            for u in group:
                errors[u] = ['board: ' + board_error] if board_error else []
                for endpoint in ('row', 'step'):
                    try:
                        data = todo[u, endpoint].result()
                        if endpoint == 'row':
                            metadata[u] = data
                            rows[u] = next((r for r in data['gaps'] if r['id'] == u), {})
                            if not rows[u] and u not in data.get('withdrawn', {}):
                                raise ValueError('Missing exact desk row')
                        else:
                            if data.get('gap') != u or not data.get('state'):
                                raise ValueError('Missing exact desk step')
                            steps[u] = data
                    except Exception as exc:
                        errors[u].append(f'{endpoint}: {exc}')
        fetch_round(units)
        for u in requested:
            pairs[u].update(related(rows.get(u)) | related(steps.get(u)))
            pairs[u].discard(u)
        extra = sorted(set().union(*pairs.values()) - set(units))
        fetch_round(extra)
        units.extend(extra)
        hits = prior_prs(units, errors)
        for u in units:
            try:
                numbers = desk_pr_numbers(rows.get(u, {}))
            except ValueError as exc:
                errors[u].append(f'desk PR list: {exc}')
                continue
            for number in numbers:
                if number in hits[u]:
                    hits[u][number]['evidence'].append('desk')
                    continue
                try:
                    pr = github_api(f'repos/{REPO}/pulls/{number}')
                    if pr['number'] != number or pr['state'] not in ('open', 'closed'):
                        raise ValueError('Invalid pull request metadata')
                    hits[u][number] = {
                        'number': number, 'title': pr['title'], 'state': 'MERGED' if pr['merged_at'] else pr['state'].upper(),
                        'url': pr['html_url'], 'headRefName': pr['head']['ref'], 'headRefOid': pr['head']['sha'],
                        'evidence': ['desk'],
                    }
                except Exception as exc:
                    errors[u].append(f'desk PR #{number}: {exc}')
        pr_by_number = {pr['number']: pr for items in hits.values() for pr in items.values()}
        expected_heads = {number: pr['headRefOid'] for number, pr in pr_by_number.items() if pr.get('headRefOid')}
        paths, path_errors = changed_paths(pr_by_number, expected_heads)
        closed = {pr['number'] for items in hits.values() for pr in items.values() if pr['state'] == 'CLOSED'}
        history = {number: pool.submit(checker_history, number) for number in closed}
        try:
            sha, names = tree.result()
            tree_error = None
        except Exception as exc:
            sha, names, tree_error = None, [], str(exc)
        result = {}
        for u in units:
            br, row, step = board_rows.get(u, {}), rows.get(u, {}), steps.get(u, {})
            declared_path = row.get('file')
            kind = row.get('kind')
            files = [f'{GITHUB}/blob/{sha}/{OUTSIDE}/{n}' for n in names if theorem_filename(u, n, declared_path, kind)]
            if tree_error:
                errors[u].append('main tree: ' + tree_error)
            prs = sorted(hits[u].values(), key=lambda pr: pr['number'])
            desk_open = row.get('pr_open', 0)
            if type(desk_open) is not int or desk_open < 0:
                errors[u].append('Invalid desk open PR count')
            elif desk_open > sum(pr['state'] == 'OPEN' for pr in prs):
                errors[u].append('Desk lists more open PRs than GitHub lookup found')
            accepted = False
            for pr in prs:
                number = pr['number']
                pr['theorem_files'] = sorted(
                    path for path, change in paths[number].items()
                    if change not in ('REMOVED', 'DELETED')
                    and path.startswith(OUTSIDE + '/')
                    and theorem_filename(u, path[len(OUTSIDE) + 1:], declared_path, kind)
                )
                pr['value_suffixes'] = sorted({
                    suffix.group(1) for path in pr['theorem_files'] if (suffix := VALUE_SUFFIX.search(path))
                }, key=int)
                pr['file_match'] = 'verified' if pr['theorem_files'] else 'unknown' if number in path_errors else 'no matching theorem file'
                if number in path_errors:
                    errors[u].append(f'PR #{number} file list: {path_errors[number]}')
                if pr['state'] == 'CLOSED':
                    try:
                        record_checker_history(pr, history[number].result())
                        accepted |= pr['checker_accepted'] and bool(pr['theorem_files']) and number not in path_errors
                    except Exception as exc:
                        errors[u].append(f'PR #{number} checker history: {exc}')
            state = step.get('state')
            holders = br.get('holders')
            try:
                count = holder_count(br, row, step)
            except ValueError as exc:
                errors[u].append(f'holders: {exc}')
                count = None
            active_pr = any(pr['state'] in ('OPEN', 'MERGED') and pr['theorem_files'] for pr in prs)
            uncertain_closed = any(
                pr['state'] == 'CLOSED' and (
                    pr.get('checker_accepted_at_unverified_revision')
                    or pr['theorem_files']
                    and (not pr.get('latest_checker_at_head') or pr['latest_checker_at_head']['result'] == 'FAULT')
                )
                for pr in prs
            )
            withdrawn = metadata.get(u, {}).get('withdrawn', {})
            if not isinstance(withdrawn, dict):
                errors[u].append('Invalid desk withdrawal metadata')
                withdrawn = {}
            reason = br.get('reason') or step.get('reason')
            set_aside = (
                state in ('set_aside', 'withdrawn') or reason in ('set_aside', 'withdrawn')
                or 'set aside' in str(step.get('say', '')).lower() or u in withdrawn
            )
            if accepted:
                status = 'previously accepted'
            elif files or active_pr or state in ('merged', 'checked', 'submitted'):
                status = 'already filed'
            elif set_aside or count or state in ('leased', 'reserved') or br.get('offerable') is False or row.get('offerable_now') is False:
                status = 'occupied'
            elif errors[u] or uncertain_closed or state != 'open' or br.get('offerable') is not True or row.get('offerable_now') is not True:
                status = 'unknown'
            else:
                status = 'clear (no active or accepted theorem filing observed)' if prs else 'clear (no public match observed)'
            result[u] = {
                'status': status, 'state': state, 'reason': reason, 'set_aside': set_aside,
                'desk_note': step.get('say'), 'holders': holders, 'holder_count': count,
                'offerable_on_board': br.get('offerable'), 'offerable_on_row': row.get('offerable_now'),
                'board': desk_url('board'), 'row': desk_url('row', u), 'step': desk_url('step', u),
                'main_files': files, 'pull_requests': prs, 'historical_acceptance': accepted,
                'closed_filing_uncertain': uncertain_closed, 'errors': errors[u],
                **{key: row[key] for key in ('kind', 'statement', 'template', 'value_max', 'file', 'imports') if key in row},
            }
    for u in requested:
        r = result[u]
        linked = {p: result[p]['status'] for p in sorted(pairs[u])}
        r['explicit_pairs'] = linked
        r['pair_cautions'] = [caution for p in linked if (caution := pair_caution(p, result[p]))]
        if r['status'].startswith('clear') and r['pair_cautions']:
            r['status'] = 'unknown'
    return {'observed_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'main_commit': sha,
            'requested': requested, 'units': result, 'limit': 'A clear result is a timestamped public observation. Search indexing, nonstandard PR titles and branch names, or subsequent filings can hide a conflict. Closed acceptance requires a checker verdict associated with the current PR head and a matching path. Compare the exact Lean statement and value against the current desk unit before relying on that evidence.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('units', nargs='+', metavar='L-family-number')
    parser.add_argument('--git-dir', type=Path, help='Read an existing Git object store containing the current upstream main commit. The default reads the local proofs checkout when it has that commit, otherwise fetches into a disposable temporary directory.')
    args = parser.parse_args()
    if not all(UNIT.fullmatch(u) for u in args.units):
        parser.error('Expected desk unit IDs such as L-pcx-189')
    print(json.dumps(run(list(dict.fromkeys(args.units)), args.git_dir), indent=2))
