"""Synthetic-only re-gate: committed gate bytes, append-only history, no execution side effects."""

import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import campaign_fakes as fakes
from campaign import ledger, regate
from campaign import policy

NOW = "2026-12-14T00:00:00+00:00"
COMMIT = "a" * 40
STUB = '''import json, sys
assert sys.argv[2:] == ['--stage', 'all', '--strict', '--json']
print(json.dumps({'checks': [], 'strict_failures': [], 'progress': {'stage_reached': 'synthetic'}}))
'''


class RegateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.world = fakes.World(self.root, ["u1", "u2"])
        self.book = self.world.open()
        self.addCleanup(self.book.close)
        self.workspace = self.world.workspace_root / "metabolights/MTBLS9000/u1"
        (self.workspace / "provenance").mkdir(parents=True)
        (self.workspace / "provenance/run-manifest.json").write_text('{}', encoding='utf-8')
        self.original_record = self.workspace / "campaign-record.json"
        self.original_record.write_text('{"terminal_reason":"outputs_produced"}', encoding='utf-8')
        self.old_report = self.world.directory / "gate/u1/03-final.json"
        self.old_report.parent.mkdir(parents=True)
        self.old_report.write_text('{"old":true}', encoding='utf-8')
        self.book.transition("u1", "done", NOW, terminal_reason="outputs_produced", gate_exit_final=2,
                             workspace=str(self.workspace), gate=("final", {
                                 "outcome": "ran", "exit_code": 2, "gate_commit": "old-commit",
                                 "report_path": str(self.old_report),
                                 "report_sha256": hashlib.sha256(self.old_report.read_bytes()).hexdigest(),
                             }))
        self.script = self.root / "synthetic-gate.py"
        self.script.write_text(STUB, encoding='utf-8')

    def run_gate(self, units=None, **kwargs):
        return regate.record(self.book, units or ['u1'], workspace_root=self.world.workspace_root,
                             script=self.script, gate_commit=COMMIT, now=NOW, **kwargs)

    def snapshot(self):
        return {table: [tuple(row) for row in self.book.connection.execute(f'SELECT * FROM {table}')]
                for table in ('unit', 'transition', 'attempt', 'console_run', 'approval', 'campaign', 'runner', 'request')}

    def test_done_unit_appends_without_touching_old_verdict_or_any_other_table(self):
        old = self.book.gate_verdicts()
        snapshot = self.snapshot()
        record = self.original_record.read_bytes()
        [result] = self.run_gate()
        self.assertEqual(snapshot, self.snapshot())
        self.assertEqual(record, self.original_record.read_bytes())
        rows = self.book.gate_verdicts()
        self.assertEqual(old, rows[:-1])
        self.assertEqual('regate', rows[-1]['detail'])
        self.assertEqual(COMMIT, rows[-1]['gate_commit'])
        self.assertEqual(0, rows[-1]['exit_code'])
        self.assertEqual('{"old":true}', self.old_report.read_text(encoding='utf-8'))
        self.assertEqual(result['verdict_id'], rows[-1]['verdict_id'])
        event = json.loads(self.book.events('regate')[-1]['detail_json'])
        self.assertEqual(result['verdict_id'], event['verdict_id'])
        for path, sha in (('report_path', 'report_sha256'), ('record_path', 'record_sha256')):
            self.assertEqual(event[sha], hashlib.sha256(Path(event[path]).read_bytes()).hexdigest())
        self.assertFalse(event['terminal_updated'])
        self.assertFalse(event['catalog_updated'])
        self.assertFalse(self.world.catalog.runs)
        self.assertFalse((self.workspace / 'raw').exists())

    def test_second_regate_appends_again_and_keeps_first_supplement(self):
        [first] = self.run_gate()
        path = Path(first['record_path'])
        before = path.read_bytes()
        [second] = self.run_gate()
        self.assertEqual(3, len(self.book.gate_verdicts()))
        self.assertNotEqual(first['record_path'], second['record_path'])
        self.assertNotEqual(first['verdict']['report_path'], second['verdict']['report_path'])
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(2, len(self.book.events('regate')))

    def test_non_done_or_missing_unit_refuses_before_any_gate(self):
        for units in (['u2'], ['u1', 'u2'], ['missing']):
            with self.subTest(units=units), patch.object(regate.GatePort, 'run') as gate:
                with self.assertRaises(ledger.LedgerError):
                    self.run_gate(units)
                gate.assert_not_called()
        self.assertEqual(1, len(self.book.gate_verdicts()))

    def test_explicit_distinct_unit_keys_required(self):
        for keys in ([], ['u1', 'u1'], ['../u1']):
            with self.subTest(keys=keys), self.assertRaises(ledger.LedgerError):
                regate.record(self.book, keys, workspace_root=self.world.workspace_root,
                              script=self.script, gate_commit=COMMIT, now=NOW)

    def test_revoked_execution_approval_does_not_allow_execution_or_block_gate(self):
        self.book.revoke('approval-1', 'Synthetic Person', 'synthetic stop', NOW)
        snapshot = self.snapshot()
        self.run_gate()
        self.assertEqual(snapshot, self.snapshot())

    def test_claimed_runner_refuses_without_starting_or_stopping_it(self):
        self.book.connection.execute('UPDATE runner SET pid=123 WHERE id=1')
        with patch.object(regate.GatePort, 'run') as gate, self.assertRaisesRegex(ledger.LedgerError, 'runner'):
            self.run_gate()
        gate.assert_not_called()
        self.assertEqual(123, self.book.runner()['pid'])

    def test_changed_state_during_gate_refuses_append(self):
        def invalidate(*_args):
            self.book.transition('u1', 'invalidated_after_done', NOW, terminal_reason='synthetic invalidation')
            return {'outcome': 'timeout', 'gate_commit': COMMIT}
        with patch.object(regate.GatePort, 'run', side_effect=invalidate):
            with self.assertRaisesRegex(ledger.LedgerError, 'no longer done'):
                self.run_gate()
        self.assertEqual(1, len(self.book.gate_verdicts()))
        self.assertEqual([], self.book.events('regate'))

    def test_invalid_workspace_refuses(self):
        for path in (self.root, self.world.directory, self.world.workspace_root / 'missing'):
            with self.subTest(path=path):
                self.book.update('u1', NOW, workspace=str(path))
                with self.assertRaises(ledger.LedgerError):
                    self.run_gate()

    def test_report_errors_are_not_passing_verdicts(self):
        for stub in ('raise RuntimeError("synthetic crash")', 'print("not json")',
                     'import time; time.sleep(2)'):
            with self.subTest(stub=stub):
                self.script.write_text(stub, encoding='utf-8')
                [result] = self.run_gate(timeout=0.1)
                self.assertFalse(result['verdict']['report_parsed'])
                self.assertTrue(policy.gate_report_problem(result['verdict']))
        self.assertEqual(4, len(self.book.gate_verdicts()))

    def test_a_failing_report_is_appended_not_promoted_to_completed(self):
        self.script.write_text(STUB.replace("'checks': []", "'checks': [{'check_id':'CLS-3','status':'fail'}]")
                               + '\nsys.exit(2)\n', encoding='utf-8')
        [result] = self.run_gate()
        self.assertEqual(2, result['verdict']['exit_code'])
        self.assertEqual(['CLS-3'], result['verdict']['fail_ids'])
        self.assertEqual('outputs_produced', self.book.unit('u1')['terminal_reason'])

    def test_bad_commit_and_timeout_refuse(self):
        with self.assertRaisesRegex(ledger.LedgerError, 'commit'):
            regate.record(self.book, ['u1'], workspace_root=self.world.workspace_root,
                          script=self.script, gate_commit='HEAD', now=NOW)
        for timeout in (0, -1, float('nan'), float('inf')):
            with self.subTest(timeout=timeout), self.assertRaisesRegex(ledger.LedgerError, 'timeout'):
                self.run_gate(timeout=timeout)

    def test_command_exports_named_commit_and_appends_only_named_done_unit(self):
        repository = self.root / 'gate-repo'
        repository.mkdir()
        def git(*args):
            return subprocess.check_output(['git', '-C', str(repository), *args],
                                           stderr=subprocess.STDOUT, text=True).strip()
        git('init')
        git('config', 'user.email', 'synthetic@example.invalid')
        git('config', 'user.name', 'Synthetic Test')
        script = repository / 'scripts/verify-run-invariants.py'
        script.parent.mkdir()
        script.write_text(STUB, encoding='utf-8')
        git('add', '.')
        git('commit', '-m', 'Synthetic named gate')
        commit = git('rev-parse', 'HEAD')
        script.write_text('raise RuntimeError("dirty must not execute")', encoding='utf-8')
        spec = importlib.util.spec_from_file_location('regate_cli_integration',
                                                      Path(__file__).parents[1] / 'scripts/campaign-runner.py')
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cli.main(['--workspace-root', str(self.world.workspace_root),
                             '--interactive-root', str(self.root / 'no-interactive'),
                             '--catalog-root', str(self.root / 'no-catalog'),
                             'regate', '--campaign', 'test-campaign', '--unit', 'u1',
                             '--gate-repo', str(repository), '--gate-commit', commit])
        self.assertEqual(0, code, output.getvalue())
        response = json.loads(output.getvalue())
        self.assertEqual(commit, response['units'][0]['gate_commit'])
        self.assertEqual(0, response['units'][0]['verdict']['exit_code'])
        self.assertEqual('pending', self.book.unit('u2')['state'])
        self.assertEqual([], self.book.gate_verdicts('u2'))
        self.assertEqual('outputs_produced', self.book.unit('u1')['terminal_reason'])


class NamedCommitTests(unittest.TestCase):
    def test_named_commit_exports_committed_gate_not_dirty_working_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            def git(*args):
                return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.STDOUT,
                                               text=True).strip()
            git('init')
            git('config', 'user.email', 'synthetic@example.invalid')
            git('config', 'user.name', 'Synthetic Test')
            gate = root / 'scripts/verify-run-invariants.py'
            gate.parent.mkdir()
            gate.write_text(STUB, encoding='utf-8')
            git('add', '.')
            git('commit', '-m', 'Synthetic gate')
            commit = git('rev-parse', 'HEAD')
            gate.write_text('raise RuntimeError("dirty must not execute")', encoding='utf-8')
            with regate.gate_snapshot(root, commit) as (script, actual):
                self.assertEqual(commit, actual)
                self.assertEqual(STUB, script.read_text(encoding='utf-8'))
            self.assertFalse(script.exists())
            with self.assertRaises(ledger.LedgerError):
                with regate.gate_snapshot(root, 'missing-commit'):
                    self.fail('missing commit exported')

    def test_cli_requires_unit_and_commit_and_never_creates_absent_ledger(self):
        spec = importlib.util.spec_from_file_location('regate_cli', Path(__file__).parents[1] / 'scripts/campaign-runner.py')
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        with contextlib.redirect_stderr(io.StringIO()):
            for args in (['regate', '--campaign', 'c'], ['regate', '--campaign', 'c', '--gate-commit', COMMIT]):
                with self.assertRaises(SystemExit):
                    cli.parser().parse_args(args)
        with tempfile.TemporaryDirectory() as temporary, contextlib.redirect_stderr(io.StringIO()):
            root = Path(temporary) / 'analysis'
            # Handler-level test avoids the unrelated C:-drive production workspace policy on synthetic fixtures.
            args = cli.parser().parse_args(['regate', '--campaign', 'synthetic', '--unit', 'u1', '--gate-commit', COMMIT])
            args.workspace_root = root
            with self.assertRaises(cli.Unapproved):
                cli.command_regate(args)
            self.assertFalse(root.exists())


if __name__ == '__main__':
    unittest.main()
