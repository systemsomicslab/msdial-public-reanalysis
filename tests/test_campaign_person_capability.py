"""A frozen person request requires functional support, never just a release number.

All campaigns and modules here are synthetic; no backend, live ledger or Console is used.
"""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

import test_campaign_contract as contract
import campaign_fakes
import test_campaign_curated_selection as triaged
import test_campaign_plan as plans
from campaign import ledger, plan, ports


class CapabilityTests(unittest.TestCase):
    pin = "person_decided_acquisition"
    marker = "PERSON_DECIDED_ACQUISITION_CAPABILITY"
    capability = "campaign_person_decided_acquisition"
    request = "person_decided_acquisition_request"
    guard = "_person_acquisition_interactive_problem"
    required = "person_acquisition_required"

    def test_separation_requires_exact_marker_and_boolean_pin(self):
        from campaign import policy

        flag = "person_decided_separation"
        marker = "campaign_person_decided_separation"
        for value in (True, "other", None, marker):
            module = types.SimpleNamespace(PERSON_DECIDED_SEPARATION_CAPABILITY=value)
            self.assertIs(ports.person_decided_separation(module), value == marker)
        for value in (False, None, 1, "true", True):
            pins = {"interactive": {flag: value}}
            unit = {"unit_id": "synthetic", "person_decided_separation_request": {}}
            problems = plan.approval_problems({"pins": pins, "units": [unit]}, [])
            self.assertEqual(any(marker in problem for problem in problems), value is not True)
            self.assertFalse(plan._person_separation_interactive_problem(pins, [{}]))
        self.assertIn("interactive." + flag, policy.pin_differences({"interactive": {flag: True}}, {}))

    def test_probe_checks_exact_code_marker_not_release(self):
        for marker, expected in ((None, False), (True, False), ("other", False), (self.capability, True)):
            with self.subTest(marker=marker):
                module = types.SimpleNamespace(__version__="99.99.99")
                if marker is not None:
                    setattr(module, self.marker, marker)
                self.assertIs(getattr(ports, self.pin)(module), expected)

    def test_person_log_extensions_are_optional_not_required_fields(self):
        from campaign import curated

        self.assertEqual(("by", "question_code", "answer", "channel"), curated.REVIEW_LOG_KINDS["person_answer"])
        self.assertEqual({"header_event", "header_event_derivation", "acquisition_acceptance"},
                         set(curated.REVIEW_LOG_OPTIONAL_FIELDS["person_answer"]))

    @unittest.skipUnless(contract.AVAILABLE, "Interactive and Catalog test modules are unavailable")
    def test_both_pin_and_port_report_the_same_marker(self):
        from msdial_app import repository_reanalysis as rr

        port = ports.InteractivePort()
        reader = ports.PinReader(console_path="", extractor_path="", libraries={})
        for marker, expected in ((None, False), (self.capability, True)):
            with self.subTest(marker=marker), patch.object(
                    rr, self.marker, marker, create=True), patch.object(
                    ports, "git_state", return_value={"commit": "synthetic", "dirty": False}):
                self.assertIs(port.capabilities()[self.pin], expected)
                self.assertIs(reader.code()["interactive"][self.pin], expected)

    def test_guard_applies_only_to_frozen_requests_and_requires_boolean_true(self):
        requested = [{"curated_selection": {self.request: {"synthetic": True}}}]
        for capability in (None, False, "true", 1, True):
            with self.subTest(capability=capability):
                pins = {"interactive": {"version": "99.99.99", self.pin: capability}}
                self.assertEqual(bool(getattr(plan, self.guard)(pins, requested)),
                                 capability is not True)
                self.assertEqual(getattr(plan, self.guard)(pins, [{}]), "")
        self.assertTrue(getattr(plan, self.required)([{"curated_selection": {self.request: {}}}]))
        self.assertFalse(getattr(plan, self.required)([{"curated_selection": {"other": True}}]))

    @unittest.skipUnless(contract.AVAILABLE, "Interactive and Catalog test modules are unavailable")
    def test_plan_refuses_unsupported_frozen_request_and_accepts_supported_one(self):
        fixture = triaged.PlanFromTriageTests("test_a_passing_triage_plans_each_unit_on_its_own_files")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        triage_root = triaged.write_triage(fixture.root)
        original = plan._curated_units

        def freeze_request(*args, **kwargs):
            entries = original(*args, **kwargs)
            for entry in entries:
                entry["curated_selection"][self.request] = {"synthetic": True}
            return entries

        with patch.object(plan, "_curated_units", side_effect=freeze_request):
            with self.assertRaisesRegex(plan.PlanError, self.capability):
                fixture.manifest(triage_root)
            probe = getattr(plan, self.guard)

            def supported_pin(pins, units):
                pins["interactive"][self.pin] = True
                return probe(pins, units)

            with patch.object(plan, self.guard, side_effect=supported_pin):
                manifest = fixture.manifest(triage_root)
            self.assertTrue(all(self.request in unit["curated_selection"] for unit in manifest["units"]))

    def test_approval_checks_frozen_pin_even_for_a_hand_built_manifest(self):
        manifest = {"pins": {"interactive": {"version": "99.99.99"}},
                    "units": [{"unit_id": "synthetic", "curated_selection": {self.request: {}}}]}
        self.assertTrue(any(self.capability in message for message in plan.approval_problems(manifest, [])))
        manifest["pins"]["interactive"][self.pin] = True
        self.assertFalse(any(self.capability in message for message in plan.approval_problems(manifest, [])))
        manifest["pins"]["interactive"].pop(self.pin)
        manifest["units"][0]["curated_selection"].pop(self.request)
        self.assertFalse(any(self.capability in message for message in plan.approval_problems(manifest, [])))

    def test_verify_env_reads_the_recorded_pin_from_a_real_ledger_campaign_row(self):
        for capability in ("person_decided_acquisition", "person_member_reassignment", "person_decided_separation"):
            with self.subTest(capability=capability):
                self.check_environment(capability)

    def check_environment(self, capability):
        from unittest.mock import MagicMock

        cli = plans.runner_cli
        for requested in (None, False, True):
            with tempfile.TemporaryDirectory() as temporary:
                world = campaign_fakes.World(Path(temporary), ["synthetic-unit"])
                if requested is not None:
                    world.campaign["pins"]["interactive"][capability] = requested
                with ledger.Ledger(Path(temporary) / "environment.sqlite", durable=False) as book:
                    book.create(world.campaign, world.approval, world.units, world.groups,
                                "2026-12-15T00:00:00+00:00")
                    campaign = book.campaign()
            self.assertNotIn("units", campaign)
            for supported in (False, True):
                with self.subTest(requested=requested, supported=supported):
                    environment = MagicMock()
                    environment.campaign = campaign
                    capabilities = dict.fromkeys(("classify_preflight", "preflight_authorization", "disposition_hold",
                                                  "authorized_cleanup"), True)
                    capabilities[capability] = supported
                    environment.interactive.capabilities.return_value = capabilities
                    environment.backend = None
                    output = io.StringIO()
                    with patch.object(cli, "Environment", return_value=environment), patch.object(
                            plans.policy, "pin_differences", return_value=[]), patch.object(
                            plans.policy, "disk_reserve", return_value=0), patch.object(
                            plans.machine, "summary", return_value={}), patch.object(
                            ports.LocalDisk, "usage", return_value=(100, 100)), contextlib.redirect_stdout(output):
                        environment.catalog.lock_module.campaign_lock_status.return_value = {}
                        code = cli.command_verify_env(types.SimpleNamespace())
                    report = json.loads(output.getvalue())
                    expected = [capability] if requested and not supported else []
                    self.assertEqual(report["missing_capabilities"], expected)
                    self.assertEqual(code, cli.EXIT_ENVIRONMENT if expected else cli.EXIT_OK)


class ReassignmentCapabilityTests(CapabilityTests):
    pin = "person_member_reassignment"
    marker = "PERSON_MEMBER_REASSIGNMENT_CAPABILITY"
    capability = "campaign_person_member_reassignment"
    request = "person_member_reassignment_request"
    guard = "_person_reassignment_interactive_problem"
    required = "person_reassignment_required"
