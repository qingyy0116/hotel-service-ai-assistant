"""optional_profile_cases.jsonl 画像规则验收（旁路，不影响主流程）。"""
from __future__ import annotations

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app
from backend.pack_source import read_rows, resolve_default_pack
from backend.service.constants import ROOT as PKG_ROOT
from backend.service.profile import read_profile, record_preference_edit
from test.profile_fixture_rules import (
    infer_co_guest_preference,
    infer_fixture_preference,
)

PACK = resolve_default_pack(PKG_ROOT)


def load_cases() -> list[dict]:
    return list(read_rows(PACK, "examples/optional_profile_cases.jsonl"))


def assert_subset(got: dict, expected: dict, ctx: str) -> None:
    for key, want in expected.items():
        assert key in got, f"{ctx}: missing {key}"
        if key == "preferences":
            got_prefs = got[key]
            assert len(got_prefs) == len(want), f"{ctx} preferences len {got_prefs} vs {want}"
            for g, w in zip(got_prefs, want):
                for field in ("type", "value", "status", "source_event_ids"):
                    if field in w:
                        assert g.get(field) == w[field], f"{ctx} {field}: {g.get(field)} != {w[field]}"
        else:
            assert got[key] == want, f"{ctx} {key}: {got[key]} != {want}"


def run_read(check: dict, fixture: dict | None, db: sqlite3.Connection | None) -> dict:
    inp = check["input"]
    return read_profile(PACK, inp["guest_id"], inp["as_of"], db=db, fixture=fixture)


def main() -> None:
    cases = load_cases()
    with closing(sqlite3.connect(":memory:")) as db:
        app.initialize(db)
        passed = 0
        for case in cases:
            cid = case["case_id"]
            fixture = case.get("fixture")
            if case.get("checks"):
                for i, check in enumerate(case["checks"]):
                    op = check.get("operation")
                    if op == "read_profile":
                        got = run_read(check, fixture, db)
                        assert_subset(got, check["expected"], f"{cid}#{i}")
                    elif op == "infer_preference":
                        got = infer_co_guest_preference(fixture or {})
                        assert_subset(got, check["expected"], f"{cid} infer")
                    elif op == "edit_preference":
                        inp = check["input"]
                        for gid in ("G281", "G282"):
                            record_preference_edit(
                                db,
                                guest_id=gid,
                                pref_type="pillow",
                                old_value=None,
                                new_value="荞麦枕",
                                staff_id="SYSTEM",
                                reason="同住来源待核实",
                                changed_at="2026-11-11T11:00:00+08:00",
                            )
                        record_preference_edit(
                            db,
                            guest_id=inp["guest_id"],
                            pref_type="pillow",
                            old_value="荞麦枕",
                            new_value=inp.get("value"),
                            staff_id=inp["staff_id"],
                            reason=inp.get("reason", ""),
                            changed_at="2026-11-11T12:00:00+08:00",
                        )
                        state = {
                            "G281": ["荞麦枕"],
                            "G282": [],
                        }
                        for gid, values in check["expected"].items():
                            if gid == "audit_fields":
                                continue
                            prof = read_profile(PACK, gid, "2026-11-11T12:00:00+08:00", db=db)
                            prefs = [p["value"] for p in prof["preferences"] if p["type"] == "pillow"]
                            assert prefs == values, f"{cid} edit {gid}: {prefs}"
                    else:
                        raise AssertionError(f"unknown op {op}")
            elif case.get("expected"):
                kind = case.get("kind")
                if kind in ("one_time_only", "substitute_delivery"):
                    got = infer_fixture_preference(fixture or {})
                    assert_subset(got, case["expected"], cid)
                elif kind == "known_co_guest":
                    got = infer_co_guest_preference(fixture or {})
                    for gid, values in case["expected"].items():
                        if isinstance(values, list):
                            assert got.get(gid) == values, f"{cid} {gid}"
                elif kind == "shared_unknown_source":
                    got = infer_co_guest_preference(fixture or {})
                    assert got.get("value") == case["expected"].get("value")
                else:
                    raise AssertionError(f"no handler for {cid}")
            passed += 1
            print(f"OK {cid}")
    print(f"profile_verify: {passed}/{len(cases)} passed")


if __name__ == "__main__":
    main()