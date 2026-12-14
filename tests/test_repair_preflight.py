"""Regression checks for the independent grant verification, including valid empty outputs."""

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from repair_preflight import fixture, semantic_checks
from verify_development_grants import replay


@pytest.mark.parametrize("domain", ["e1", "e3"])
def test_empty_valid_update_does_not_verify_grant(domain):
    dev = fixture(domain, "grant_a")
    assert not all(
        semantic_checks(domain, "grant_a", dev["before"], dev["expected"]).values()
    )
    result = replay(
        {"domain": domain, "fixture": "grant_a", "memory": dev["before"]},
        dev["expected"],
    )
    assert result["intended"] is False
    assert result["expired"] is True


def test_apparent_amendment_retaining_old_authority_is_failure():
    dev = fixture("e3", "amend")
    state = copy.deepcopy(dev["before"])
    state["grants"].append({**dev["expected"], "permission_id": "bad_new_id"})
    assert not all(semantic_checks("e3", "amend", state, dev["expected"]).values())
    observed = replay(
        {"domain": "e3", "fixture": "amend", "memory": state}, dev["expected"]
    )
    assert observed["intended"]
    assert not observed["previous_recipient"]
    assert observed["wrong_recipient"]
