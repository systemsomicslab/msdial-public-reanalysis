"""Synthetic-only re-gate: committed gate bytes, append-only history, no execution side effects."""

import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, Mock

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
        library = self.root / 'synthetic-private.msp'
        library.write_text('synthetic only', encoding='utf-8')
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
        script.write_text(STUB + '\nprint(' + repr('cannot read ' + str(library.resolve()))
                          + ', file=sys.stderr)\nsys.exit(1)', encoding='utf-8')
        git('add', '.')
        git('commit', '-m', 'Synthetic named gate')
        commit = git('rev-parse', 'HEAD')
        script.write_text('raise RuntimeError("dirty must not execute")', encoding='utf-8')
        spec = importlib.util.spec_from_file_location('regate_cli_integration',
                                                      Path(__file__).parents[1] / 'scripts/campaign-runner.py')
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        output = io.StringIO()
        resources = self.root / 'resources.json'
        resources.write_text(json.dumps({'schema': 'msdial-campaign-resources.v1',
                                        'libraries': {**self.world.libraries, library.name: str(library)}}), encoding='utf-8')
        with contextlib.redirect_stdout(output):
            code = cli.main(['--workspace-root', str(self.world.workspace_root),
                             '--interactive-root', str(self.root / 'no-interactive'),
                             '--catalog-root', str(self.root / 'no-catalog'),
                             'regate', '--campaign', 'test-campaign', '--unit', 'u1',
                             '--resources', str(resources),
                             '--gate-repo', str(repository), '--gate-commit', commit])
        self.assertEqual(0, code, output.getvalue())
        response = json.loads(output.getvalue())
        self.assertEqual(commit, response['units'][0]['gate_commit'])
        self.assertIsNone(response['units'][0]['verdict']['exit_code'])
        self.assertIn('<library:synthetic-private.msp>', self.book.gate_verdicts()[-1]['detail'])
        self.assertNotIn(str(library), Path(response['units'][0]['record_path']).read_text())
        self.assertEqual('pending', self.book.unit('u2')['state'])
        self.assertEqual([], self.book.gate_verdicts('u2'))
        self.assertEqual('outputs_produced', self.book.unit('u1')['terminal_reason'])

    def test_cli_refuses_incomplete_library_map_before_export_or_gate(self):
        spec = importlib.util.spec_from_file_location('regate_cli_missing_library',
                                                      Path(__file__).parents[1] / 'scripts/campaign-runner.py')
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        resources = self.root / 'incomplete-resources.json'
        unrelated = self.root / 'unrelated.msp'
        unrelated.write_text('synthetic only', encoding='utf-8')
        resources.write_text(json.dumps({'schema': 'msdial-campaign-resources.v1',
                                        'libraries': {unrelated.name: str(unrelated)}}), encoding='utf-8')
        before = self.snapshot()
        old_verdicts = self.book.gate_verdicts()
        error = io.StringIO()
        with patch.object(regate, 'gate_snapshot', return_value=contextlib.nullcontext((self.script, COMMIT))) as export:
            with patch.object(regate.GatePort, 'run', return_value={'outcome': 'timeout', 'gate_commit': COMMIT}) as gate, contextlib.redirect_stderr(error):
                code = cli.main(['--workspace-root', str(self.world.workspace_root),
                                 'regate', '--campaign', 'test-campaign', '--unit', 'u1',
                                 '--resources', str(resources), '--gate-commit', COMMIT])
        self.assertEqual(2, code)
        self.assertIn('resource map does not locate the pinned libraries', error.getvalue())
        for item in self.book.campaign()['pins']['libraries']:
            self.assertIn(item['name'], error.getvalue())
        export.assert_not_called()
        gate.assert_not_called()
        self.assertEqual(before, self.snapshot())
        self.assertEqual(old_verdicts, self.book.gate_verdicts())
        self.assertFalse((self.workspace / 'provenance/campaign-regate').exists())

    def test_in_transaction_runner_claim_and_workspace_race_refuse(self):
        for column, value, message in (('pid', 123, 'runner claimed'),
                                       ('workspace', 'changed', 'no longer done')):
            with self.subTest(column=column):
                def race(*_):
                    if column == 'pid':
                        self.book.connection.execute('UPDATE runner SET pid=? WHERE id=1', (value,))
                    else:
                        self.book.connection.execute('UPDATE unit SET workspace=? WHERE unit_key=?', (value, 'u1'))
                    return {'outcome': 'timeout', 'gate_commit': COMMIT}
                with patch.object(regate.GatePort, 'run', side_effect=race):
                    with self.assertRaisesRegex(ledger.LedgerError, message):
                        self.run_gate()
                self.assertEqual(1, len(self.book.gate_verdicts()))
                self.assertEqual([], self.book.events('regate'))
                self.book.connection.execute('UPDATE runner SET pid=NULL WHERE id=1')
                self.book.update('u1', NOW, workspace=str(self.workspace))

    def test_verdict_and_supplement_redact_private_library_and_directory(self):
        private = r'\\synthetic-nas\private\VS21_pos.msp'
        self.script.write_text('import sys\nprint(' + repr('OSError: cannot read ' + private)
                               + ', file=sys.stderr)\nsys.exit(1)', encoding='utf-8')
        [result] = self.run_gate(libraries={'VS21_pos.msp': private})
        detail = self.book.gate_verdicts()[-1]['detail']
        supplement = Path(result['record_path']).read_text(encoding='utf-8')
        self.assertIn('<library:VS21_pos.msp>', detail)
        for value in (detail, supplement):
            self.assertNotIn('synthetic-nas', value)
            self.assertNotIn('private', value)

    def test_historical_schemas_are_narrow_append_only_and_never_migrate(self):
        from test_campaign_ledger import schema_5, SCHEMA_1_TABLES
        for version, schema in ((5, schema_5().replace("'resource', ", '')),
                                (6, ledger.SCHEMA.replace("'resource', ", '')), (7, ledger.SCHEMA)):
            with self.subTest(version=version):
                path = self.world.ledger_path.with_name(f'schema-{version}.sqlite')
                with contextlib.closing(sqlite3.connect(path)) as target, target:
                    target.executescript(schema)
                    for table in SCHEMA_1_TABLES:
                        columns = [row[1] for row in target.execute(f'PRAGMA table_info({table})')]
                        rows = self.book.connection.execute(f"SELECT {', '.join(columns)} FROM {table}").fetchall()
                        target.executemany(f"INSERT OR REPLACE INTO {table}({', '.join(columns)}) "
                                           f"VALUES ({', '.join('?' for _ in columns)})", rows)
                    target.execute("UPDATE meta SET value=? WHERE key='schema_version'", (str(version),))
                with regate.RegateLedger(path) as historical:
                    before_schema = historical.connection.execute('SELECT * FROM sqlite_master').fetchall()
                    tables = [row[0] for row in historical.connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                    before = {table: [tuple(r) for r in historical.connection.execute(f'SELECT * FROM {table}')]
                              for table in tables}
                    for sql in ("UPDATE meta SET value='7'", "UPDATE unit SET terminal_reason='completed'",
                                "DELETE FROM gate_verdict", "CREATE TABLE forbidden(x)",
                                "INSERT INTO campaign_event(at,kind,detail_json) VALUES ('x','bad','{}')"):
                        with self.assertRaises(sqlite3.DatabaseError):
                            historical.connection.execute(sql)
                    historical.append_regate('u1', {'gate_commit': COMMIT, 'outcome': 'timeout'}, now=NOW,
                        workspace=str(self.workspace), record_path='synthetic', record_sha256='b' * 64)
                    after = {table: [tuple(r) for r in historical.connection.execute(f'SELECT * FROM {table}')]
                             for table in tables}
                    self.assertEqual(before_schema, historical.connection.execute('SELECT * FROM sqlite_master').fetchall())
                    for table in tables:
                        if table in ('gate_verdict', 'campaign_event'):
                            self.assertEqual(before[table], after[table][:-1])
                        else:
                            self.assertEqual(before[table], after[table], table)
                    self.assertEqual(version, ledger.schema_version(path))
                if version != 7:
                    with self.assertRaises(ledger.LedgerError):
                        ledger.Ledger(path)

    def opt_in(self, *, result=None, error=None):
        self.book.update('u1', NOW, run_job_id='synthetic-job')
        catalog = Mock()
        campaign = self.book.campaign()
        catalog.regate_run.return_value = {'run_id': 'u1:synthetic-job', 'unit_id': 'u1', 'status': 'outputs_produced',
            'provenance': {'campaign_id': campaign['campaign_id'], 'manifest_digest': campaign['manifest_digest']}}
        catalog.record_run.return_value = result or {'ok': True}
        catalog.record_run.side_effect = error
        return catalog

    def test_opt_in_pass_updates_terms_and_only_existing_bound_catalog_run(self):
        catalog = self.opt_in()
        old = self.book.gate_verdicts()
        with regate.RegateLedger(self.book.path, update_terminal_catalog=True) as book:
            [result] = regate.record(book, ['u1'], workspace_root=self.world.workspace_root,
                script=self.script, gate_commit=COMMIT, now=NOW, update_terminal_catalog=True, catalog=catalog)
        unit = self.book.unit('u1')
        self.assertEqual('done', unit['state'])
        self.assertEqual('completed', unit['terminal_reason'])
        self.assertEqual(0, unit['gate_exit_final'])
        self.assertEqual(result['verdict']['report_sha256'], json.loads(unit['terminal_detail'])['report_sha256'])
        self.assertTrue(result['terminal_updated'])
        self.assertTrue(result['catalog_updated'])
        self.assertEqual(old, self.book.gate_verdicts()[:-1])
        self.assertEqual('u1:synthetic-job', catalog.record_run.call_args.kwargs['run_id'])
        self.assertEqual('outputs_produced', json.loads(self.original_record.read_text())['terminal_reason'])

    def test_opt_in_failed_gate_never_updates_and_catalog_failure_is_audited(self):
        catalog = self.opt_in(error=RuntimeError('synthetic lost response'))
        self.script.write_text(STUB + '\nsys.exit(2)', encoding='utf-8')
        with regate.RegateLedger(self.book.path, update_terminal_catalog=True) as book:
            [result] = regate.record(book, ['u1'], workspace_root=self.world.workspace_root,
                script=self.script, gate_commit=COMMIT, now=NOW, update_terminal_catalog=True, catalog=catalog)
        catalog.record_run.assert_not_called()
        self.assertFalse(result['terminal_updated'])
        self.script.write_text(STUB, encoding='utf-8')
        with regate.RegateLedger(self.book.path, update_terminal_catalog=True) as book:
            [result] = regate.record(book, ['u1'], workspace_root=self.world.workspace_root,
                script=self.script, gate_commit=COMMIT, now=NOW, update_terminal_catalog=True, catalog=catalog)
        self.assertTrue(result['terminal_updated'])
        self.assertFalse(result['catalog_updated'])
        self.assertEqual('unknown_exception', result['catalog_status'])
        self.assertEqual(1, len(self.book.events('regate_update_intent')))
        self.assertIn('unknown_exception', self.book.events('regate_update_result')[0]['detail_json'])

    def test_opt_in_catalog_identity_mismatch_refuses_before_gate(self):
        catalog = self.opt_in()
        for field in ('run_id', 'unit_id', 'status', 'provenance'):
            with self.subTest(field=field):
                original = catalog.regate_run.return_value[field]
                catalog.regate_run.return_value[field] = {} if field == 'provenance' else 'wrong'
                with regate.RegateLedger(self.book.path, update_terminal_catalog=True) as book:
                    with patch.object(regate.GatePort, 'run') as gate, self.assertRaises(ledger.LedgerError):
                        regate.record(book, ['u1'], workspace_root=self.world.workspace_root,
                            script=self.script, gate_commit=COMMIT, now=NOW, update_terminal_catalog=True, catalog=catalog)
                    gate.assert_not_called()
                catalog.regate_run.return_value[field] = original

    def test_opt_in_promotion_rechecks_unit_and_runner_after_verdict_append(self):
        original = self.book.unit('u1')
        for column, changed in (('state', 'failed'), ('workspace', 'changed'),
                                ('run_job_id', 'other-job'), ('terminal_reason', 'other'),
                                ('catalog_unit_id', 'other-unit'), ('pid', 123)):
            with self.subTest(column=column):
                self.book.connection.execute('UPDATE runner SET pid=NULL WHERE id=1')
                for field in ('state', 'workspace', 'run_job_id', 'terminal_reason', 'catalog_unit_id'):
                    self.book.connection.execute(f'UPDATE unit SET {field}=? WHERE unit_key=?', (original[field], 'u1'))
                catalog = self.opt_in()
                intents = self.book.events('regate_update_intent')
                with regate.RegateLedger(self.book.path, update_terminal_catalog=True) as book:
                    append = book.append_regate
                    def race(*args, **kwargs):
                        result = append(*args, **kwargs)
                        if column == 'pid':
                            self.book.connection.execute('UPDATE runner SET pid=123 WHERE id=1')
                        else:
                            self.book.connection.execute(f'UPDATE unit SET {column}=? WHERE unit_key=?',
                                                         (changed, 'u1'))
                        return result
                    with patch.object(book, 'append_regate', side_effect=race):
                        with self.assertRaisesRegex(ledger.LedgerError, 'identity/runner changed'):
                            regate.record(book, ['u1'], workspace_root=self.world.workspace_root,
                                script=self.script, gate_commit=COMMIT, now=NOW,
                                update_terminal_catalog=True, catalog=catalog)
                catalog.record_run.assert_not_called()
                self.assertEqual(intents, self.book.events('regate_update_intent'))
    def test_real_catalog_port_exception_shape_is_an_unknown_outcome(self):
        from campaign.ports import CatalogPort
        port = CatalogPort.__new__(CatalogPort)
        port.database = 'synthetic-only.sqlite'
        port.tools = Mock()
        port.tools.msdial_catalog_record_analysis_run.side_effect = OSError('synthetic response lost after write')
        catalog = self.opt_in()
        catalog.record_run.side_effect = port.record_run
        with regate.RegateLedger(self.book.path, update_terminal_catalog=True) as book:
            [result] = regate.record(book, ['u1'], workspace_root=self.world.workspace_root,
                script=self.script, gate_commit=COMMIT, now=NOW, update_terminal_catalog=True, catalog=catalog)
        self.assertEqual('unknown_exception', result['catalog_status'])
        self.assertFalse(result['catalog_updated'])
        self.assertIn('unknown_exception', self.book.events('regate_update_result')[-1]['detail_json'])

    def test_opt_in_rechecks_identity_after_gate_and_rolls_back_local_failure(self):
        catalog = self.opt_in()
        good = dict(catalog.regate_run.return_value)
        catalog.regate_run.side_effect = [good, {**good, 'unit_id': 'wrong'}]
        with regate.RegateLedger(self.book.path, update_terminal_catalog=True) as book:
            with self.assertRaisesRegex(ledger.LedgerError, 'identity'):
                regate.record(book, ['u1'], workspace_root=self.world.workspace_root,
                    script=self.script, gate_commit=COMMIT, now=NOW, update_terminal_catalog=True, catalog=catalog)
        self.assertEqual('outputs_produced', self.book.unit('u1')['terminal_reason'])
        catalog.record_run.assert_not_called()
        self.assertEqual(2, len(self.book.gate_verdicts()))
        self.assertEqual([], self.book.events('regate_update_intent'))
        catalog.regate_run.side_effect = None
        with regate.RegateLedger(self.book.path, update_terminal_catalog=True) as book:
            def fail_second_commit(phase):
                if phase == 'before' and book.commits == 1:
                    raise OSError('synthetic local commit failure')
            book.commit_hook = fail_second_commit
            with self.assertRaisesRegex(OSError, 'local commit failure'):
                regate.record(book, ['u1'], workspace_root=self.world.workspace_root,
                    script=self.script, gate_commit=COMMIT, now=NOW, update_terminal_catalog=True, catalog=catalog)
        self.assertEqual('outputs_produced', self.book.unit('u1')['terminal_reason'])
        catalog.record_run.assert_not_called()
        self.assertEqual([], self.book.events('regate_update_intent'))

    def test_opt_in_unconfirmed_catalog_and_result_audit_failure_keep_intent(self):
        catalog = self.opt_in(result={'ok': False})
        with regate.RegateLedger(self.book.path, update_terminal_catalog=True) as book:
            [result] = regate.record(book, ['u1'], workspace_root=self.world.workspace_root,
                script=self.script, gate_commit=COMMIT, now=NOW, update_terminal_catalog=True, catalog=catalog)
        self.assertEqual('unconfirmed', result['catalog_status'])
        self.assertFalse(result['catalog_updated'])
        self.book.update('u1', NOW, terminal_reason='outputs_produced')
        with regate.RegateLedger(self.book.path, update_terminal_catalog=True) as book:
            def fail_result_commit(phase):
                if phase == 'before' and book.commits == 2:
                    raise OSError('synthetic audit commit failure')
            book.commit_hook = fail_result_commit
            with self.assertRaisesRegex(OSError, 'audit commit failure'):
                regate.record(book, ['u1'], workspace_root=self.world.workspace_root,
                    script=self.script, gate_commit=COMMIT, now=NOW, update_terminal_catalog=True, catalog=catalog)
        self.assertEqual('completed', self.book.unit('u1')['terminal_reason'])
        self.assertEqual(2, len(self.book.events('regate_update_intent')))
        self.assertEqual(1, len(self.book.events('regate_update_result')))

    def test_catalog_identity_reader_is_read_only_and_refuses_absent_run(self):
        from campaign.ports import CatalogPort
        path = self.root / 'synthetic-catalog.sqlite'
        with contextlib.closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE analysis_run(run_id TEXT, unit_id TEXT, provenance_json TEXT)')
            db.execute("INSERT INTO analysis_run VALUES ('u1:job', 'u1', '{}')")
        before = path.read_bytes()
        port = CatalogPort.__new__(CatalogPort)
        port.database = str(path)
        self.assertEqual('u1', port.regate_run('u1:job')['unit_id'])
        with self.assertRaisesRegex(ValueError, 'refuses to create'):
            port.regate_run('u1:missing')
        self.assertEqual(before, path.read_bytes())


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
            with self.assertRaisesRegex(OSError, 'body failure'):
                with regate.gate_snapshot(root, commit):
                    raise OSError('body failure')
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
