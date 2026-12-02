import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))

import pnp_public

spec = importlib.util.spec_from_file_location('candidate_preflight', TOOLS / 'candidate-preflight.py')
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)

UNIT = 'L-pcx-189'
TWIN = 'L-pcx-190'
VALUE = 'V_pcx_189__k27.lean'
PATH = f'{pnp_public.OUTSIDE}/{VALUE}'
HEAD = 'b' * 40


class PreflightTests(unittest.TestCase):
    def run_observation(self, *, main=(), prs=(), paths=None, path_errors=None,
                        history=(), pair_withdrawn=False, malformed_holders=False, desk_open=0,
                        pair_reason=None, pair_held=0, missing_holders=False, desk_fields=None):
        def desk(endpoint, unit=None):
            if endpoint == 'board':
                return {'gaps': [
                    {'id': UNIT, 'offerable': True, 'held': 0,
                     **({} if missing_holders else {'holders': []})},
                    {'id': TWIN, 'offerable': not (pair_withdrawn or pair_reason or pair_held),
                     'twin_of': UNIT, 'reason': pair_reason, 'held': pair_held, 'holders': []},
                ]}
            if endpoint == 'row':
                if unit == TWIN and pair_withdrawn:
                    return {'gaps': [], 'withdrawn': {TWIN: {}}}
                fields = desk_fields if unit == UNIT and desk_fields else {}
                return {'gaps': [{'id': unit, 'offerable_now': True, 'pr_open': desk_open if unit == UNIT else 0,
                                  **fields}]}
            return {'gap': unit, 'state': 'withdrawn' if unit == TWIN and pair_withdrawn else 'open',
                    'holders': 'unexpected' if unit == UNIT and malformed_holders else 0}

        def prior(units, errors):
            return {unit: {pr['number']: dict(pr) for pr in prs} if unit == UNIT else {} for unit in units}

        with (
            patch.object(preflight, 'get_desk', side_effect=desk),
            patch.object(preflight, 'main_tree', return_value=('a' * 40, main)),
            patch.object(preflight, 'prior_prs', side_effect=prior),
            patch.object(preflight, 'changed_paths', return_value=(paths or {}, path_errors or {})),
            patch.object(preflight, 'checker_history', return_value=list(history)),
        ):
            return preflight.run([UNIT], None)['units'][UNIT]

    def test_value_suffix_on_main_counts_as_filed(self):
        row = self.run_observation(main=[VALUE, 'V_pcx_1890__k27.lean'])
        self.assertEqual(row['status'], 'already filed')
        self.assertEqual(len(row['main_files']), 1)

    def test_current_desk_kind_and_suffix_select_proof_file(self):
        self.assertTrue(preflight.theorem_filename(UNIT, VALUE, kind='value'))
        self.assertFalse(preflight.theorem_filename(UNIT, VALUE, kind='prove'))
        self.assertFalse(preflight.theorem_filename(UNIT, 'L_pcx_189.lean', kind='value'))
        self.assertFalse(preflight.theorem_filename(UNIT, 'V_pcx_189__k0027.lean', kind='value'))

    def test_exact_desk_target_is_included_in_observation(self):
        targets = [
            {'kind': 'value', 'template': 'True', 'value_max': 30, 'imports': ['Mathlib']},
            {'kind': 'prove', 'statement': 'False → True', 'file': f'{pnp_public.OUTSIDE}/L_pcx_189.lean',
             'imports': ['Mathlib']},
        ]
        for metadata in targets:
            with self.subTest(kind=metadata['kind']):
                row = self.run_observation(desk_fields=metadata)
                self.assertEqual({key: row[key] for key in metadata}, metadata)

    def test_open_pr_requires_matching_theorem_path(self):
        pr = {'number': 42, 'state': 'OPEN'}
        self.assertTrue(self.run_observation(prs=[pr], paths={42: {'README.md': 'MODIFIED'}})['status'].startswith('clear'))
        self.assertTrue(self.run_observation(prs=[pr], paths={42: {PATH: 'DELETED'}})['status'].startswith('clear'))
        self.assertEqual(self.run_observation(prs=[pr], paths={42: {PATH: 'ADDED'}})['status'], 'already filed')

    def test_closed_accepted_and_fault_dispositions(self):
        pr = {'number': 42, 'state': 'CLOSED', 'headRefOid': HEAD}
        for result, status in [('ACCEPTED', 'previously accepted'), ('FAULT', 'unknown')]:
            with self.subTest(result=result):
                row = self.run_observation(prs=[pr], paths={42: {PATH: 'ADDED'}},
                                           history=[{'result': result, 'exit': None, 'checked_commit': HEAD[:10]}])
                self.assertEqual(row['status'], status)
                self.assertEqual(row['pull_requests'][0]['value_suffixes'], ['27'])

    def test_closed_acceptance_at_an_old_revision_is_inconclusive(self):
        for files in ({PATH: 'ADDED'}, {PATH: 'DELETED'}, {'README.md': 'MODIFIED'}):
            with self.subTest(files=files):
                row = self.run_observation(
                    prs=[{'number': 42, 'state': 'CLOSED', 'headRefOid': HEAD}], paths={42: files},
                    history=[{'result': 'ACCEPTED', 'exit': 0, 'checked_commit': 'a' * 10}],
                )
                self.assertFalse(row['historical_acceptance'])
                self.assertTrue(row['closed_filing_uncertain'])
                self.assertEqual(row['status'], 'unknown')

    def test_closed_history_keeps_acceptance_and_latest_verdict_at_head(self):
        head_accept = {'result': 'ACCEPTED', 'exit': 0, 'checked_commit': HEAD[:10]}
        head_fault = {'result': 'FAULT', 'exit': 7, 'checked_commit': HEAD[:10]}
        other_accept = {'result': 'ACCEPTED', 'exit': 0, 'checked_commit': 'a' * 10}
        row = self.run_observation(
            prs=[{'number': 42, 'state': 'CLOSED', 'headRefOid': HEAD}], paths={42: {PATH: 'ADDED'}},
            history=[head_accept, head_fault, other_accept],
        )
        pr = row['pull_requests'][0]
        self.assertEqual(pr['latest_checker'], other_accept)
        self.assertEqual(pr['latest_checker_at_head'], head_fault)
        self.assertTrue(pr['checker_accepted'])
        self.assertTrue(pr['checker_accepted_at_unverified_revision'])
        self.assertEqual(row['status'], 'previously accepted')

    def test_incomplete_file_list_is_inconclusive(self):
        row = self.run_observation(
            prs=[{'number': 42, 'state': 'CLOSED'}], paths={42: {}}, path_errors={42: 'Incomplete PR file list'},
        )
        self.assertEqual(row['status'], 'unknown')
        self.assertIn('Incomplete PR file list', row['errors'][0])

    def test_reverse_pair_withdrawal_preserves_offered_primary(self):
        row = self.run_observation(pair_withdrawn=True)
        self.assertTrue(row['status'].startswith('clear'))
        self.assertEqual(row['explicit_pairs'][TWIN], 'occupied')

    def test_pair_scheduling_preserves_offered_primary(self):
        for reason in ('twin_primary_open', 'refutation_waits'):
            with self.subTest(reason=reason):
                row = self.run_observation(pair_reason=reason)
                self.assertTrue(row['status'].startswith('clear'))
                self.assertEqual(row['explicit_pairs'][TWIN], 'occupied')

    def test_pair_holder_requests_statement_check(self):
        row = self.run_observation(pair_held=1, pair_reason='twin_primary_open')
        self.assertEqual(row['status'], 'unknown')
        self.assertIn('Check the paired statement', row['pair_cautions'][0]['reason'])

    def test_bad_holder_metadata_is_inconclusive(self):
        for args in [{'malformed_holders': True}, {'missing_holders': True}]:
            with self.subTest(args=args):
                row = self.run_observation(**args)
                self.assertEqual(row['status'], 'unknown')
                self.assertIsNone(row['holder_count'])

    def test_desk_reports_open_pr_missing_from_search(self):
        row = self.run_observation(desk_open=1)
        self.assertEqual(row['status'], 'unknown')
        self.assertIn('Desk lists more open PRs', row['errors'][0])

    def test_only_authorized_bot_reports_checker_verdict(self):
        def comment(login, kind, body):
            return {'user': {'login': login, 'type': kind}, 'body': body, 'created_at': '2026-01-01',
                    'html_url': 'https://github.com/example/proofs/pull/42#issuecomment-1'}

        comments = [
            [comment('other[bot]', 'Bot', '**ACCEPTED**')],
            [comment('pequalnp-intake[bot]', 'User', '**ACCEPTED**'),
             comment('pequalnp-intake-2[bot]', 'Bot',
                     'Checked on the base repository at commit `bbbbbbbbbb`.\n\n**FAULT (checker exit 7)**')],
        ]
        with patch.object(preflight, 'github_api', return_value=comments) as api:
            history = preflight.checker_history(42)
        self.assertEqual([(verdict['result'], verdict['exit']) for verdict in history], [('FAULT', 7)])
        self.assertEqual(history[0]['checked_commit'], HEAD[:10])
        self.assertIn('--paginate', api.call_args.args)

    def test_file_pagination_detects_cursor_cycles(self):
        def page(cursor):
            return {'repository': {'p42': {'changedFiles': 3, 'files': {
                'nodes': [], 'pageInfo': {'hasNextPage': True, 'endCursor': cursor},
            }}}}

        with patch.object(pnp_public, 'graphql', side_effect=[page('one'), page('two'), page('one')]):
            _, problems = pnp_public.changed_paths({42})
        self.assertEqual(problems, {42: 'Invalid file-list cursor'})

    def test_file_pagination_discards_paths_if_pr_head_changes(self):
        first = {'changedFiles': 2, 'headRefOid': HEAD, 'files': {
            'nodes': [{'path': PATH, 'changeType': 'ADDED'}], 'pageInfo': {'hasNextPage': True, 'endCursor': 'next'},
        }}
        second = {'headRefOid': 'c' * 40}
        with patch.object(pnp_public, 'graphql', side_effect=[{'repository': {'p42': first}},
                                                             {'repository': {'p42': second}}]):
            paths, problems = pnp_public.changed_paths({42}, {42: HEAD})
        self.assertEqual(paths, {42: {}})
        self.assertEqual(problems, {42: 'PR head changed during lookup'})

    def test_title_and_head_pages_preserve_evidence_and_report_search_cap(self):
        pr = {'number': 42, 'state': 'CLOSED', 'headRefName': UNIT, 'title': f'Prove {UNIT}',
              'url': 'https://github.com/example/proofs/pull/42'}
        head = {'nodes': [pr], 'pageInfo': {'hasNextPage': False}}
        title_page = {'nodes': [], 'pageInfo': {'hasNextPage': True, 'endCursor': 'title-page'}, 'issueCount': 1001}
        with patch.object(preflight, 'graphql', side_effect=[{'repository': {'p0': head}, 'p1': title_page},
                                                            {'p0': head}]):
            errors = {UNIT: []}
            hits = preflight.prior_prs([UNIT], errors)
        self.assertEqual(hits[UNIT][42]['evidence'], ['head', 'title'])
        self.assertIn('1,000-result limit', errors[UNIT][0])


if __name__ == '__main__':
    unittest.main()
