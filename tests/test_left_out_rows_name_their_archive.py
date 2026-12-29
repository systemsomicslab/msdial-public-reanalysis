"""A row that names a file names its archive wherever the deposit's archives share a path, also a row left out.

A unit held for polarity switching alone is run once per polarity, and the rows of those runs are built from what the
parent's left-out rows say of their files (validate-triage.py derive_polarity_split). Expander 1.7.0 gave such a row its
archive only where the row's own path was in several archives. Where another file of the deposit was (a pooled QC of one
name in each batch's archive), the run's rows named no archive, and Interactive, which then unpacks each archive to a
folder of its own, refused them after the download (curated_selection_member_unresolved).

The names and the data are invented; nothing is downloaded and no Console runs.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from typing import Any
from unittest import mock

sys.dont_write_bytecode = True
TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import test_campaign_contract as contract  # noqa: E402  (puts scripts/ and Interactive on the path)
import test_triage_same_name_in_several_archives as same  # noqa: E402
from campaign import curated  # noqa: E402

try:
    from msdial_app import archive_placement, curated_selection, mcp_server, repository_reanalysis  # noqa: E402
    from msdial_app.archives import ExtractionLimits  # noqa: E402
    SEVERAL_ARCHIVES = contract.AVAILABLE and hasattr(archive_placement, "SAME_NAME_IN_SEVERAL_ARCHIVES")
except ImportError:  # pragma: no cover - an Interactive before 0.5.86, or none
    SEVERAL_ARCHIVES = False

ex, vt = same.ex, same.vt
ACC, UNIT = same.ACC, same.POS
SAMPLES = ("S1", "S2")
# Two batches: every sample's file is in one archive only, the pooled QC has one name in both.
SHARED_QC = {"b1.zip": {"S1.mzML": b"one", "QC1.mzML": b"pooled, batch 1"},
             "b2.zip": {"S2.mzML": b"two", "QC1.mzML": b"pooled, batch 2"}}
NO_SHARED_PATH = {"b1.zip": {"S1.mzML": b"one", "QC1.mzML": b"pooled, batch 1"},
                  "b2.zip": {"S2.mzML": b"two", "QC2.mzML": b"pooled, batch 2"}}
# No raw file has a name twice, but each archive has a read-me file of its own.
SHARED_README = {name: {**members, "readme.txt": name.encode("ascii")} for name, members in NO_SHARED_PATH.items()}


def listing(archives: dict[str, dict[str, bytes]]) -> list[tuple[str, str, int, str]]:
    return [(archive, path, len(data), f"{zlib.crc32(data):08X}")
            for archive, members in archives.items() for path, data in members.items()]


def tsv(archives: dict[str, dict[str, bytes]]) -> bytes:
    lines = ["archive\tpath\tsize\tcrc32"] + ["\t".join(map(str, row)) for row in listing(archives)]
    return ("\n".join(lines) + "\n").encode("utf-8")


def handoff(archives: dict[str, dict[str, bytes]]) -> dict:
    return {"schema": "msdial-repository-reanalysis-handoff.v1", "repository": "metabolomics_workbench",
            "accession": ACC, "analysis_unit_id": UNIT, "title": ACC,
            "technical_settings": {"separation": "LC-MS", "ion_mode": "Both", "acquisition_mode": "DDA",
                                   "untargeted": True, "target_omics": "Metabolomics", "chromatography": "HILIC"},
            "files": [{"path": name, "role": "raw", "size_bytes": len(packed(members)), "checksum": "",
                       "download_url": f"https://repository.invalid/{name}"} for name, members in archives.items()],
            "sample_count": len(SAMPLES), "blocking_reasons": [],
            "class_proposal": {
                "proposal_id": "p1", "unit_id": UNIT, "status": "accepted", "selected_fields": [], "rationale": "None.",
                "contrast_definition": {"kind": "abstention", "class_label": "All", "reason": "no_declared_factor"},
                "assignments": [{"sample_id": sample, "class_label": "All"} for sample in SAMPLES]}}


def samples() -> list[dict]:
    return [{"sample_id": sample, "raw_file": f"{sample}.mzML", "attributes": {}} for sample in SAMPLES]


def input_files(archives: dict[str, dict[str, bytes]]) -> dict[str, bytes]:
    return {f"{UNIT}/handoff.json": json.dumps(handoff(archives)).encode("utf-8"),
            f"{UNIT}/samples.json": json.dumps(samples()).encode("utf-8"), "all.members.tsv": tsv(archives)}


def packed(members: dict[str, bytes]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for path, content in members.items():
            archive.writestr(zipfile.ZipInfo(path), content)
    return data.getvalue()


def group(name: str, **changes) -> dict:
    return {"id": name,
            "file": {"role": "sample", "ion_mode": "switching", "chromatography": "HILIC", "acquisition_mode": "DDA",
                     "basis": "inferred"},
            "evidence": [{"source": "filename_token", "field": "name", "value": "{member_path}"}],
            "disposition": {"exclude": "polarity_switching", "detail": "Each file holds both polarities."},
            "confidence": "high", "rationale": "The study declares polarity switching.", **changes}


def spec(sample_id: Any = None) -> dict:
    held = {"status": "needs_person", "confidence": "high", "rationale": "Every file holds both polarities.",
            "unit_technical": {"ion_mode": "switching", "chromatography": "HILIC", "acquisition_mode": "DDA"},
            "flags": [{"code": "polarity_switching", "certainty": "confirmed", "detail": "Declared.", "groups": ["samples"]}],
            "needs_person": [{"code": "polarity_switching", "question": "Run the files once per polarity?",
                              "groups": ["samples"]}]}
    qc = group("qcs", applies_to="members", match={"regex": "(^|/)QC"})
    qc["file"] = {**qc["file"], "role": "qc"}
    return {"schema": "msdial-unit-triage-spec.v1", "accession": ACC, "phase": "pre_download",
            "structure": "Two batches, one archive each, with the pooled QC of the batch in it.",
            "evidence_sources": [{"source": "archive_listing", "detail": "Read before download."}],
            "groups": [group("samples", applies_to="rows",
                             match={"unit": UNIT, "sample_id": sample_id or {"regex": "^S"}}), qc],
            "exceptions": [], "units": {UNIT: held}}


def payload(archives: dict[str, dict[str, bytes]], document: dict | None = None) -> bytes:
    result = ex.expand(json.dumps(document or spec()).encode("utf-8"), ex.inputs_from_files(input_files(archives)),
                       same.expansion.CTX, spec_name=f"{ACC}.spec.json")
    assert result.ok, same.messages(result)
    return result.payloads[UNIT]


def left_out(archives: dict[str, dict[str, bytes]], document: dict | None = None) -> list[tuple]:
    return [(row["member_path"], row.get("archive", "(not said)")) for row in
            json.loads(payload(archives, document))["excluded_rows"]]


class TheExpanderNamesTheArchive(unittest.TestCase):
    def test_a_left_out_row_names_its_archive_where_another_path_is_in_several(self) -> None:
        self.assertEqual(left_out(SHARED_QC), [("S1.mzML", "b1.zip"), ("S2.mzML", "b2.zip")])

    def test_every_item_that_names_a_file_does(self) -> None:
        """Kept or left out, a row or a member: one rule."""
        document = spec("S1")
        document["groups"].append(group("kept", applies_to="rows", match={"unit": UNIT, "sample_id": "S2"},
                                        disposition={"keep": UNIT}))
        document["groups"][-1]["file"]["ion_mode"] = "positive"
        document["units"][UNIT]["unit_technical"]["ion_mode"] = "positive"
        made = json.loads(payload(SHARED_QC, document))
        self.assertEqual({name: [(item["member_path"], item["archive"]) for item in made[name]]
                          for name in ("rows", "excluded_rows", "excluded_members")},
                         {"rows": [("S2.mzML", "b2.zip")], "excluded_rows": [("S1.mzML", "b1.zip")],
                          "excluded_members": [("QC1.mzML", "b1.zip"), ("QC1.mzML", "b2.zip")]})

    def test_a_path_that_is_no_raw_file_counts_as_well(self) -> None:
        """Interactive compares every file of the archives, so two different read-me files give each its own folder."""
        self.assertEqual(left_out(SHARED_README), [("S1.mzML", "b1.zip"), ("S2.mzML", "b2.zip")])

    def test_a_row_without_a_file_names_no_archive(self) -> None:
        archives = {"b1.zip": {"QC1.mzML": b"1", "S1.mzML": b"one"}, "b2.zip": {"QC1.mzML": b"2"}}
        self.assertEqual(left_out(archives), [("S1.mzML", "b1.zip"), (None, "(not said)")])

    def test_a_listing_without_a_shared_path_reads_as_before(self) -> None:
        self.assertEqual(left_out(NO_SHARED_PATH), [("S1.mzML", "(not said)"), ("S2.mzML", "(not said)")])
        one = {"b1.zip": {**NO_SHARED_PATH["b1.zip"], **NO_SHARED_PATH["b2.zip"]}}
        self.assertEqual(left_out(one), [("S1.mzML", "(not said)"), ("S2.mzML", "(not said)")])

    def test_one_archive_listed_twice_is_one_archive(self) -> None:
        files = {**input_files(NO_SHARED_PATH), "again.members.tsv": tsv(NO_SHARED_PATH)}
        result = ex.expand(json.dumps(spec()).encode("utf-8"), ex.inputs_from_files(files), same.expansion.CTX,
                           spec_name=f"{ACC}.spec.json")
        self.assertTrue(result.ok, same.messages(result))
        self.assertFalse(any("archive" in row for row in json.loads(result.payloads[UNIT])["excluded_rows"]))


class _Triaged(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def children(self, archives: dict[str, dict[str, bytes]], *, without_archive: bool = False) -> dict[str, dict]:
        """The planner's polarity children of the expanded unit, each passed by the validator as the plan asks it."""
        folder = self.root / "triage" / ACC
        for name, data in input_files(archives).items():
            (folder / "inputs" / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / "inputs" / name).write_bytes(data)
        data = payload(archives)
        if without_archive:
            parent = json.loads(data)
            for row in parent["excluded_rows"]:
                row.pop("archive", None)
            data = json.dumps(parent).encode("utf-8")
        (folder / f"{UNIT}.json").write_bytes(data)
        written = curated.write_polarity_split_children(
            accession_dir=folder, triage_root=self.root / "triage", unit_id=UNIT, out_dir=self.root / "campaign")
        table = folder / "inputs" / "all.members.tsv"
        out = {}
        for mode, split in written.items():
            report = vt.validate(folder, vt.read_catalog(folder / "inputs"), vt.read_listing(table), listing_files=[table],
                                 payload_only=True, polarity_split=[split["path"]])
            self.assertEqual(report.verdict, "pass", [f.as_dict() for f in report.findings])
            out[mode] = split
        return out


class ThePlannersChildren(_Triaged):
    def test_each_childs_rows_name_the_archive(self) -> None:
        children = self.children(SHARED_QC)
        self.assertEqual(sorted(children), ["negative", "positive"])
        for split in children.values():
            child = json.loads(split["path"].read_bytes())
            self.assertEqual([(row["member_path"], row["archive"]) for row in child["rows"]],
                             [("S1.mzML", "b1.zip"), ("S2.mzML", "b2.zip")])
            self.assertEqual([(m["member_path"], m["archive"]) for m in child["added_members"]],
                             [("QC1.mzML", "b1.zip"), ("QC1.mzML", "b2.zip")])


class _Client:
    """The network: the archives' own bytes for their addresses."""

    def __init__(self, archives: dict[str, dict[str, bytes]]):
        self.payloads = {f"https://repository.invalid/{name}": packed(members) for name, members in archives.items()}

    def download(self, url, destination, _maximum_bytes, progress_callback=None):
        data, destination = self.payloads[url], Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        return {"path": str(destination), "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "md5": hashlib.md5(data).hexdigest(), "resumed_from_bytes": 0,
                "attempts": [{"attempt": 1, "outcome": "completed"}]}

    def content_length(self, url) -> int:
        return len(self.payloads[url])


@unittest.skipUnless(SEVERAL_ARCHIVES, "Interactive 0.5.86 or later is not where this test looks (MSDIAL_INTERACTIVE_ROOT)")
class InteractiveTakesTheChildren(_Triaged):
    def setUp(self) -> None:
        super().setUp()
        for patcher in (mock.patch.object(repository_reanalysis, "LEASE_EXTRACTION_LIMITS", ExtractionLimits(reserve_bytes=0)),
                        mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "c"), "APPDATA": str(self.root / "c")})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def lease(self, archives: dict[str, dict[str, bytes]], split: dict) -> dict:
        """Interactive's project of one child, downloaded by its accession store: what the campaign's download does."""
        source = split["path"].read_bytes()
        original = input_files(archives)[f"{UNIT}/handoff.json"]
        context = {"triage": json.loads(source), "triage_sha256": hashlib.sha256(source).hexdigest(),
                   "triage_path": str(split["path"]), "handoff_file_sha256": hashlib.sha256(original).hexdigest(),
                   "listing": curated_selection.parse_archive_listing(tsv(archives)), "child_key": ""}
        project, _workspace = mcp_server._project_from_analysis_unit_handoff(  # noqa: SLF001
            {**handoff(archives), "sample_metadata": samples()}, curated_selection=context)
        typed = repository_reanalysis.project_from_dict(project)
        typed.eligible, typed.selection_status, typed.blocking_reasons = True, "eligible", []
        workspace = Path(tempfile.mkdtemp(dir=self.root))
        lease = repository_reanalysis.create_download_lease(
            typed, workspace, 10**9, client=_Client(archives), store_mode="always")
        return repository_reanalysis.read_manifest(lease["manifest_path"])

    def test_both_runs_get_the_files_of_their_rows(self) -> None:
        for name, archives in (("a pooled QC", SHARED_QC), ("a read-me file", SHARED_README)):
            for mode, split in self.children(archives).items():
                with self.subTest(name, ion_mode=mode):
                    manifest = self.lease(archives, split)
                    raw = Path(manifest["raw_directory"])
                    held = {path.relative_to(raw / "data").as_posix(): path.read_bytes() for path in raw.rglob("S*.mzML")}
                    self.assertEqual(held, {"a1/S1.mzML": b"one", "a2/S2.mzML": b"two"})
                    kept = manifest["project"]["repository_metadata"]["curated_selection"]["rows_kept"]
                    self.assertEqual([(row["sample_id"], row["archive"]) for row in kept], [("S1", "b1.zip"), ("S2", "b2.zip")])

    def test_rows_that_name_no_archive_are_what_it_refuses(self) -> None:
        """What expander 1.7.0 left the children: refused only once the archives were there to compare."""
        for name, archives in (("a pooled QC", SHARED_QC), ("a read-me file", SHARED_README)):
            split = self.children(archives, without_archive=True)["positive"]
            with self.subTest(name), self.assertRaises(curated_selection.CuratedSelectionError) as refused:
                self.lease(archives, split)
            self.assertEqual(refused.exception.code, curated_selection.CURATED_SELECTION_MEMBER_UNRESOLVED)

    def test_without_a_shared_path_a_row_needs_no_archive(self) -> None:
        for mode, split in self.children(NO_SHARED_PATH).items():
            with self.subTest(mode):
                self.assertFalse(any("archive" in row for row in json.loads(split["path"].read_bytes())["rows"]))
                self.lease(NO_SHARED_PATH, split)


if __name__ == "__main__":
    unittest.main()
