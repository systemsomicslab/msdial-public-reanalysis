"""One path in several archives of a study: the triage names the archive of each file, and every check compares the pair.

A study may deposit one archive per arm with the same file names in each (cells_pos.zip and medium_pos.zip, both with
S1.mzML). The archive listing then holds one path several times, each time another file. The tools kept the first archive
listed for a path, so the other files could not be named and were not seen as missing.
"""

import copy
import json
import re
import tempfile
import unittest
from pathlib import Path

import test_expand_triage_spec as expansion

ex, vt = expansion.ex, expansion.vt
curated = vt._curated()  # noqa: SLF001
ACC, POS, NEG = "ST000001", "AN000001", "AN000002"
ARCHIVES = ("cells_neg.zip", "cells_pos.zip", "medium_neg.zip", "medium_pos.zip")
NAMES = ("S1.mzML", "S2.mzML")


def listing(names=NAMES, archives=ARCHIVES) -> list[tuple[str, str, int, str]]:
    """Every archive holds the same names; every file is another."""
    return [(archive, name, 2_000_000 + 10 * i + j, f"{16 * i + j + 1:08X}")
            for i, archive in enumerate(archives) for j, name in enumerate(names)]


def rows() -> list[dict]:
    return [{"sample_id": f"{part}_{name[:2]}", "raw_file": name, "attributes": {"Part": part}}
            for part in ("cells", "medium") for name in NAMES]


def input_files(listed=None) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for unit, ion in ((POS, "Positive"), (NEG, "Negative")):
        handoff = {"repository": "metabolomics_workbench", "accession": ACC, "analysis_unit_id": unit,
                   "technical_settings": {"chromatography": "HILIC", "ion_mode": ion, "acquisition_mode": "DDA"}}
        out[f"{unit}/handoff.json"] = json.dumps(handoff).encode("utf-8")
        out[f"{unit}/samples.json"] = json.dumps(rows()).encode("utf-8")
    lines = ["archive\tpath\tsize\tcrc32"] + ["\t".join(map(str, row)) for row in (listed or listing())]
    out["all.members.tsv"] = ("\n".join(lines) + "\n").encode("utf-8")
    return out


def group(unit: str, part: str, **changes) -> dict:
    ion = "pos" if unit == POS else "neg"
    return {
        "id": f"{part}_{ion}", "applies_to": "rows", "match": {"unit": unit, "sample_id": {"regex": f"^{part}_"}},
        "resolve": {"archive": f"{part}_{ion}.zip"},
        "file": {"role": "sample", "ion_mode": "positive" if unit == POS else "negative", "chromatography": "HILIC",
                 "acquisition_mode": "DDA", "basis": "declared"},
        "evidence": [{"source": "catalog_row", "field": "Part", "value": "{attribute:Part}"}],
        "disposition": {"keep": unit}, "confidence": "high", "rationale": f"The {part} rows are the files of its archive.",
        **changes}


def spec(*, groups=None, exceptions=(), units=None) -> dict:
    entries = {unit: {"status": "ready", "confidence": "high", "rationale": "One polarity, two parts.",
                      "unit_technical": {"ion_mode": ion, "chromatography": "HILIC", "acquisition_mode": "DDA"}}
               for unit, ion in ((POS, "positive"), (NEG, "negative"))}
    for unit, changes in (units or {}).items():
        entries[unit].update(changes)
    return {"schema": "msdial-unit-triage-spec.v1", "accession": ACC, "phase": "pre_download",
            "structure": "One archive per part and polarity, the same names in each.",
            "evidence_sources": [{"source": "archive_listing", "detail": "Read before download."}],
            "groups": groups if groups is not None else [group(unit, part) for unit in (POS, NEG)
                                                         for part in ("cells", "medium")],
            "exceptions": list(exceptions), "units": entries}


def expand(document: dict, listed=None):
    return ex.expand(json.dumps(document).encode("utf-8"), ex.inputs_from_files(input_files(listed)), expansion.CTX,
                     spec_name=f"{ACC}.spec.json")


def documents(result) -> dict[str, dict]:
    return {unit: json.loads(data) for unit, data in result.payloads.items()}


def messages(result) -> str:
    return "\n".join(f"{f.code}: {f.message}" for f in result.findings)


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def validate(self, payloads: dict[str, dict], listed=None):
        inputs = self.root / "inputs"
        for name, data in input_files(listed).items():
            (inputs / name).parent.mkdir(parents=True, exist_ok=True)
            (inputs / name).write_bytes(data)
        folder = self.root / ACC
        folder.mkdir(exist_ok=True)
        for unit, payload in payloads.items():
            (folder / f"{unit}.json").write_text(json.dumps(payload), encoding="utf-8")
        table = inputs / "all.members.tsv"
        return vt.validate(folder, vt.read_catalog(inputs), vt.read_listing(table), listing_files=[table], payload_only=True)

    def found(self, report, check: str, level: str | None = None) -> list[str]:
        return [f.message for f in report.findings if f.check == check and level in (None, f.level)]

    def ready(self) -> dict[str, dict]:
        result = expand(spec())
        self.assertTrue(result.ok, messages(result))
        return documents(result)


class TheSpecNamesTheArchive(_Case):
    def test_each_row_gets_the_file_of_its_groups_archive(self) -> None:
        payloads = self.ready()
        self.assertEqual([(r["sample_id"], r["member_path"], r["archive"]) for r in payloads[POS]["rows"]],
                         [("cells_S1", "S1.mzML", "cells_pos.zip"), ("cells_S2", "S2.mzML", "cells_pos.zip"),
                          ("medium_S1", "S1.mzML", "medium_pos.zip"), ("medium_S2", "S2.mzML", "medium_pos.zip")])
        self.assertEqual({r["archive"] for r in payloads[NEG]["rows"]}, {"cells_neg.zip", "medium_neg.zip"})
        report = self.validate(payloads)
        self.assertEqual(report.verdict, "pass", [f.as_dict() for f in report.findings])

    def test_the_selection_carries_each_archives_own_content(self) -> None:
        table = curated.parse_archive_listing(input_files()["all.members.tsv"])
        entries = curated.selection_canonical(self.ready()[POS], table)
        self.assertEqual({(e["archive_name"], e["member_path"]): e["crc32"] for e in entries},
                         {(a, p): c for a, p, _size, c in listing() if a.endswith("_pos.zip")})

    def test_a_row_of_several_copies_without_an_archive_is_ambiguous(self) -> None:
        plain = [group(unit, part) for unit in (POS, NEG) for part in ("cells", "medium")]
        for item in plain:
            del item["resolve"]
        result = expand(spec(groups=plain))
        self.assertFalse(result.ok)
        self.assertIn("X-AMBIGUOUS", messages(result))
        self.assertIn("4 members", messages(result))

    def test_an_archive_the_listing_does_not_have_is_refused(self) -> None:
        result = expand(spec(groups=[group(POS, "cells", resolve={"archive": "cells.zip"}), group(POS, "medium"),
                                     group(NEG, "cells"), group(NEG, "medium")]))
        self.assertIn("X-UNKNOWN-REF", messages(result))
        self.assertIn("cells.zip", messages(result))

    def test_a_copy_no_rule_covers_is_named_with_its_archive(self) -> None:
        out = group(POS, "medium", disposition={"exclude": "other", "detail": "Left out."})
        del out["resolve"]
        result = expand(spec(groups=[group(POS, "cells"), out, group(NEG, "cells"), group(NEG, "medium")]))
        self.assertIn("X-UNCOVERED-MEMBER", messages(result))
        self.assertIn("medium_pos.zip/S1.mzML", messages(result))

    def test_member_rules_select_by_archive(self) -> None:
        out = group(POS, "medium", disposition={"exclude": "other", "detail": "Left out."})
        del out["resolve"]
        left = {"id": "medium_files", "applies_to": "members", "match": {"archive": "medium_pos.zip"},
                "disposition": {"exclude": "other", "detail": "The medium is another question."},
                "confidence": "high", "rationale": "Every file of the medium archive."}
        result = expand(spec(groups=[group(POS, "cells"), out, group(NEG, "cells"), group(NEG, "medium"), left]))
        self.assertTrue(result.ok, messages(result))
        payloads = documents(result)
        self.assertEqual({(m["archive"], m["member_path"]) for m in payloads[POS]["excluded_members"]},
                         {("medium_pos.zip", "S1.mzML"), ("medium_pos.zip", "S2.mzML")})
        report = self.validate(payloads)
        self.assertEqual(report.verdict, "pass", [f.as_dict() for f in report.findings])

    def test_an_exception_names_the_archive_of_its_member(self) -> None:
        out = group(POS, "medium", disposition={"exclude": "other", "detail": "Left out."})
        del out["resolve"]
        left = {"id": "medium_files", "applies_to": "members", "match": {"archive": "medium_pos.zip"},
                "disposition": {"exclude": "other", "detail": "The medium is another question."},
                "confidence": "high", "rationale": "Every file of the medium archive."}
        kept = {**{k: group(POS, "medium")[k] for k in ("file", "evidence", "disposition", "confidence", "rationale")},
                "id": "one_file", "member": "s1.mzml", "archive": "Medium_Pos.zip"}
        groups = [group(POS, "cells"), out, group(NEG, "cells"), group(NEG, "medium"), left]
        kept["evidence"] = [{"source": "folder_token", "field": "archive", "value": "medium"}]
        kept["file"] = {**kept["file"], "basis": "inferred"}
        payload = documents(expand(spec(groups=groups, exceptions=[kept])))[POS]
        self.assertEqual([(m["archive"], m["member_path"]) for m in payload["added_members"]],
                         [("medium_pos.zip", "S1.mzML")])
        del kept["archive"]
        result = expand(spec(groups=groups, exceptions=[kept]))
        self.assertIn("X-AMBIGUOUS", messages(result))

    def test_a_row_exception_names_the_copy_or_takes_its_groups_archive(self) -> None:
        base = group(POS, "medium")
        first = {"id": "swap_1", "unit": POS, "row": {"sample_id": "medium_S1"}, "member_path": "S2.mzML",
                 "group": "medium_pos", "confidence": "medium", "rationale": "The two names were swapped."}
        second = {**first, "id": "swap_2", "row": {"sample_id": "medium_S2"}, "member_path": "S1.mzML"}
        result = expand(spec(exceptions=[first, {**second, "archive": "medium_pos.zip"}]))
        self.assertTrue(result.ok, messages(result))
        self.assertEqual([(r["member_path"], r["archive"]) for r in documents(result)[POS]["rows"][2:]],
                         [("S2.mzML", "medium_pos.zip"), ("S1.mzML", "medium_pos.zip")])
        alone = {k: v for k, v in first.items() if k != "group"} | {
            k: base[k] for k in ("disposition", "file", "evidence")}
        self.assertIn("X-AMBIGUOUS", messages(expand(spec(exceptions=[alone, second]))))
        self.assertIn("X-UNKNOWN-REF", messages(expand(spec(exceptions=[{**alone, "archive": "other.zip"}, second]))))

    def test_an_excluded_row_says_which_copy_it_was(self) -> None:
        out = group(POS, "medium", disposition={"exclude": "other", "detail": "Left out."})
        result = expand(spec(groups=[group(POS, "cells"), out, group(NEG, "cells"), group(NEG, "medium")]))
        self.assertTrue(result.ok, messages(result))
        payloads = documents(result)
        self.assertEqual([(r["member_path"], r["archive"]) for r in payloads[POS]["excluded_rows"]],
                         [("S1.mzML", "medium_pos.zip"), ("S2.mzML", "medium_pos.zip")])
        report = self.validate(payloads)
        self.assertEqual(report.verdict, "pass", [f.as_dict() for f in report.findings])

    def test_a_child_cannot_hold_a_path_kept_from_two_archives(self) -> None:
        children = {"children": [{"child_key": "a", "ion_mode": "positive", "acquisition_mode": "DDA"}]}
        kept = {"disposition": {"keep": POS, "child": "a"}}
        result = expand(spec(groups=[group(POS, "cells", **kept), group(POS, "medium", **kept), group(NEG, "cells"),
                                     group(NEG, "medium")], units={POS: children}))
        self.assertIn("X-CHILD", messages(result))
        self.assertIn("S1.mzML", messages(result))

    def test_two_archives_of_one_name_cannot_be_told_apart(self) -> None:
        twice = listing() + [("cells_pos.zip", "S1.mzML", 999_999, "0000FFFF")]
        self.assertIn("X-AMBIGUOUS", messages(expand(spec(), twice)))

    def test_a_file_outside_any_archive_cannot_be_named_beside_an_archives_copy(self) -> None:
        self.assertIn("X-AMBIGUOUS", messages(expand(spec(), listing() + [("", "S1.mzML", 999_999, "0000FFFF")])))


class NothingElseChanges(_Case):
    def one_archive(self) -> tuple[dict, list]:
        named = [("all.zip", f"{archive[:-4]}/{name}", size, crc) for archive, name, size, crc in listing()]
        groups = []
        for unit in (POS, NEG):
            for part in ("cells", "medium"):
                item = group(unit, part)
                item["resolve"] = {"within": item["resolve"]["archive"][:-4]}
                groups.append(item)
        return spec(groups=groups), named

    def test_a_listing_without_a_repeated_path_reads_as_before(self) -> None:
        document, named = self.one_archive()
        document["groups"][1]["disposition"] = {"exclude": "other", "detail": "Left out."}
        payload = documents(expand(document, named))[POS]
        self.assertEqual({r["archive"] for r in payload["rows"]}, {"all.zip"})
        self.assertTrue(payload["excluded_rows"])
        self.assertFalse(any("archive" in r for r in payload["excluded_rows"]))

    def test_archives_whose_copies_agree_are_one_file_named_by_its_path(self) -> None:
        document, named = self.one_archive()
        both = named + [("again.zip", *row[1:]) for row in named]
        payloads = documents(expand(document, both))
        self.assertEqual({r["archive"] for r in payloads[POS]["rows"]}, {"all.zip"})
        report = self.validate(payloads, both)
        self.assertEqual(report.verdict, "pass", [f.as_dict() for f in report.findings])
        self.assertFalse(self.found(report, "T-MEMBER"))

    def test_payloads_that_name_only_the_first_archive_keep_their_verdict(self) -> None:
        """What the tools wrote before: one archive for each path, the first listed. The verdict stays; a note says so."""
        payloads = self.ready()
        for payload in payloads.values():
            payload["rows"] = payload["rows"][:2]
            payload["excluded_rows"] = [
                {"row_index": i, "sample_id": f"medium_{name[:2]}", "raw_file": name, "member_path": name,
                 "reason": "other", "belongs_to_unit": None, "detail": "Left out.", "confidence": "high",
                 "rationale": "Left out."} for i, name in ((2, "S1.mzML"), (3, "S2.mzML"))]
        for row in payloads[POS]["rows"]:
            row["archive"] = "cells_neg.zip"
        payloads[NEG]["rows"] = []
        payloads[NEG]["excluded_rows"] = [
            {"row_index": i, "sample_id": row["sample_id"], "raw_file": row["raw_file"], "member_path": row["raw_file"],
             "reason": "not_in_archive", "belongs_to_unit": None, "detail": "x", "confidence": "high", "rationale": "x"}
            for i, row in enumerate(rows())]
        for item in payloads[NEG]["excluded_rows"]:
            item["reason"] = "belongs_to_other_unit"
            item["belongs_to_unit"] = POS
        payloads[NEG]["status"] = "excluded"
        payloads[NEG]["exclusion"] = {"reason": "no_files", "detail": "None of its files is there."}
        report = self.validate(payloads)
        self.assertEqual(report.verdict, "pass", [f.as_dict() for f in report.findings])
        self.assertEqual(len(self.found(report, "T-MEMBER", "note")), 1)
        self.assertIn("2 path(s)", self.found(report, "T-MEMBER", "note")[0])


class TheValidatorComparesArchiveAndPath(_Case):
    def test_an_item_without_its_archive_is_refused(self) -> None:
        for change in (None, "cells.zip"):
            with self.subTest(archive=change):
                payloads = self.ready()
                payloads[POS]["rows"][0]["archive"] = change
                self.assertTrue(any("S1.mzML" in m for m in self.found(self.validate(payloads), "T-MEMBER", "error")))

    def test_a_copy_nobody_names_holds_the_study(self) -> None:
        payloads = self.ready()
        gone = payloads[POS]["rows"].pop()
        payloads[POS]["excluded_rows"].append(
            {"row_index": gone["row_index"], "sample_id": gone["sample_id"], "raw_file": gone["raw_file"], "member_path": None,
             "reason": "other", "belongs_to_unit": None, "detail": "Left out.", "confidence": "high", "rationale": "x"})
        report = self.validate(payloads)
        self.assertEqual(report.verdict, "hold", [f.as_dict() for f in report.findings])
        self.assertIn("medium_pos.zip/s2.mzml", self.found(report, "T-MEMBER", "hold")[0])

    def test_two_units_share_a_file_only_where_the_archive_is_the_same(self) -> None:
        payloads = self.ready()
        self.assertFalse(self.found(self.validate(payloads), "T-UNIQ"))
        payloads[NEG]["rows"][0]["archive"] = "cells_pos.zip"
        self.assertTrue(any("cells_pos.zip/S1.mzML" in m for m in self.found(self.validate(payloads), "T-UNIQ", "error")))

    def test_an_exclusion_is_of_one_archives_copy(self) -> None:
        payloads = self.ready()
        entry = {"member_path": "S1.mzML", "archive": "cells_neg.zip", "reason": "belongs_to_other_unit",
                 "belongs_to_unit": NEG, "detail": "Kept by the other unit.", "confidence": "high", "rationale": "x"}
        payloads[POS]["excluded_members"] = [entry]
        report = self.validate(payloads)
        self.assertEqual(report.verdict, "pass", [f.as_dict() for f in report.findings])
        payloads[POS]["excluded_members"] = [{**entry, "archive": "cells_pos.zip"}]
        found = self.found(self.validate(payloads), "T-EXCL")
        self.assertTrue(any("also kept" in m for m in found), found)
        self.assertTrue(any("does not keep that file" in m for m in found), found)

    def test_one_content_in_two_archives_is_found_as_a_copy(self) -> None:
        payloads, listed = self.ready(), listing()
        listed[6] = ("medium_pos.zip", "S1.mzML", *next(row[2:] for row in listed if row[:2] == ("cells_pos.zip", "S1.mzML")))
        found = self.found(self.validate(payloads, listed), "T-DUP", "error")
        self.assertTrue(any("twin kept by the same unit" in m for m in found), found)
        # A copy said to be one, where the archives' files differ, is no copy.
        payloads = self.ready()
        payloads[POS]["excluded_members"] = [
            {"member_path": "S1.mzML", "archive": "medium_neg.zip", "reason": "duplicate_content", "belongs_to_unit": None,
             "detail": "x", "confidence": "high", "rationale": "x"}]
        found = self.found(self.validate(payloads), "T-EXCL", "error")
        self.assertTrue(any("no byte-identical twin" in m for m in found), found)

    def test_the_archives_name_is_read_like_a_folders(self) -> None:
        payloads = self.ready()
        payloads[POS]["rows"][0]["archive"], payloads[NEG]["rows"][0]["archive"] = "cells_neg.zip", "cells_pos.zip"
        self.assertTrue(any("says negative" in m for m in self.found(self.validate(payloads), "T-TOKEN", "error")))

    def test_what_names_members_by_path_alone_is_refused_for_such_a_path(self) -> None:
        payloads = self.ready()
        payloads[POS]["children"] = [{"child_key": "a", "ion_mode": "positive", "acquisition_mode": "DDA",
                                      "member_paths": ["S1.mzML", "S2.mzML"]}]
        found = self.found(self.validate(payloads), "T-CHILD", "error")
        self.assertTrue(any("by path alone" in m for m in found), found)
        payloads = self.ready()
        payloads[POS]["needs_person"] = [{"code": "acquisition_unresolved", "question": "Which type?", "member_paths": ["S1.mzML"],
                                          "person_decided_acquisition_by_input": {
                                              "S1.mzML": {"acquisition_type": "SWATH", "member_path": "S1.mzML"}}}]
        payloads[POS]["status"] = "needs_person"
        found = self.found(self.validate(payloads), "T-ACQUISITION", "error")
        self.assertTrue(any("by path alone" in m for m in found), found)

    def test_a_child_of_one_archives_files_still_reads(self) -> None:
        payloads = self.ready()
        row = payloads[POS]["rows"]
        payloads[POS]["excluded_rows"] = [
            {"row_index": r["row_index"], "sample_id": r["sample_id"], "raw_file": r["raw_file"], "member_path": r["member_path"],
             "archive": r["archive"], "reason": "other", "belongs_to_unit": None, "detail": "x", "confidence": "high",
             "rationale": "x"} for r in row[2:]]
        payloads[POS]["rows"] = row[:2]
        payloads[POS]["children"] = [{"child_key": "a", "ion_mode": "positive", "acquisition_mode": "DDA",
                                      "member_paths": ["S1.mzML", "S2.mzML"]}]
        report = self.validate(payloads)
        self.assertEqual(report.verdict, "pass", [f.as_dict() for f in report.findings])

    def test_a_shared_file_is_declared_through_its_path(self) -> None:
        payloads = self.ready()
        payloads[NEG]["rows"][0]["archive"] = "cells_pos.zip"
        share = {"member_paths": ["S1.mzML"], "reason": "One file, both units."}
        payloads[POS]["shared_with"] = [{"unit_id": NEG, **share}]
        payloads[NEG]["shared_with"] = [{"unit_id": POS, **share}]
        found = self.found(self.validate(payloads), "T-SHARED", "error")
        # The positive unit keeps two files of that path, so the path alone does not say which one is shared.
        self.assertTrue(found)


class PolaritySplitTests(_Case):
    def held(self, unit: str, part: str) -> dict:
        payload = copy.deepcopy(self.ready()[unit])
        taken = [row for row in payload["rows"] if row["sample_id"].startswith(part)]
        payload["rows"] = []
        payload["excluded_rows"] = [
            {"row_index": i, "sample_id": r["sample_id"], "raw_file": r["raw_file"], "member_path": r["member_path"],
             "archive": r["archive"], "reason": "polarity_switching", "belongs_to_unit": None, "detail": "Both polarities.",
             "confidence": "high", "rationale": "x"} for i, r in enumerate(taken)]
        payload["catalog_row_count"] = len(taken)
        payload["unit_technical"]["ion_mode"] = "switching"
        payload["status"] = "needs_person"
        payload["flags"] = [{"code": "polarity_switching", "certainty": "confirmed", "detail": "x"}]
        payload["needs_person"] = [{"code": "polarity_switching", "question": "Run it twice?"}]
        return payload

    def test_partners_leave_out_the_same_files_of_the_same_archives(self) -> None:
        one, other = self.held(POS, "cells"), self.held(NEG, "cells")
        for row in other["excluded_rows"]:
            row["archive"] = "cells_pos.zip"
        self.assertEqual(vt.polarity_partner(one, {POS: one, NEG: other}), (NEG, ""))
        for row in other["excluded_rows"]:
            row["archive"] = "medium_pos.zip"
        self.assertEqual(vt.polarity_partner(one, {POS: one, NEG: other}), (None, ""))
        # Payloads written before, whose rows name no archive, compare by path as they did.
        for payload in (one, other):
            for row in payload["excluded_rows"]:
                del row["archive"]
        self.assertEqual(vt.polarity_partner(one, {POS: one, NEG: other}), (NEG, ""))

    def test_a_split_child_keeps_the_archive(self) -> None:
        parent = self.held(POS, "medium")
        child = vt.derive_polarity_split(parent, "positive", triage_relative_path="x", triage_sha256="0" * 64,
                                         triage_record_sha256=None)
        self.assertEqual([row["archive"] for row in child["rows"]], ["medium_pos.zip"] * 2)
        described = {"role": "qc", "ion_mode": "switching", "chromatography": "HILIC", "acquisition_mode": "DDA",
                     "basis": "inferred", "evidence": [{"source": "filename_token", "field": "name", "value": "QC"}]}
        held = {"member_path": "QC.mzML", "reason": "polarity_switching", "belongs_to_unit": None, "detail": "x",
                "confidence": "high", "rationale": "x"}
        parent["excluded_members"] = [{**held, "archive": "cells_pos.zip", "file": described},
                                      {**held, "archive": "medium_pos.zip"}]
        child = vt.derive_polarity_split(parent, "positive", triage_relative_path="x", triage_sha256="0" * 64,
                                         triage_record_sha256=None)
        self.assertEqual([m["archive"] for m in child["added_members"]], ["cells_pos.zip"])
        self.assertEqual([(m["archive"], m.get("polarity_derivation")) for m in child["excluded_members"]],
                         [("medium_pos.zip", "not_derived_missing_file_fields")])


class TheDigestShowsTheArchive(unittest.TestCase):
    def test_a_repeated_path_is_shown_with_its_archive(self) -> None:
        import test_triage_digest as digest

        module = digest.dg
        text = module.build_digest_from_files(input_files()).decode("utf-8")
        for archive in ARCHIVES:
            self.assertIn(f"{archive}/S1.mzML", text)
        self.assertIsNone(re.search(r"(?<![/\w])S1\.mzML \(", text))


if __name__ == "__main__":
    unittest.main()
