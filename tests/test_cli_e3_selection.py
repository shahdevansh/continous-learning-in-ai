"""Exercise model/policy dispatch before a network provider is opened."""
import json
from unittest.mock import AsyncMock

import pytest

from lwim import cli, personal, provider


class OfflineProvider:
    def __init__(self, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def discover_models(self):
        return {}

    def stats(self):
        return {}


@pytest.mark.parametrize(("models", "policies", "expected"), [
    (None, None, None),
    ("gptoss", None, [("event", "gptoss")]),
    (None, "cascade", [("cascade", "qwen")]),
    (None, " event, faithful ", [("event", "qwen"), ("event", "gptoss"), ("event", "inkling"), ("faithful", "oracle")]),
    ("oracle", None, [("faithful", "oracle")]),
])
def test_e3_selection(models, policies, expected):
    assert cli.select_e3_conditions(models, policies) == expected


@pytest.mark.parametrize("filtered", [False, True])
def test_e3_run_routes_selected_conditions(monkeypatch, tmp_path, filtered):
    recorder = AsyncMock(return_value={"decision_rows": 8, "provider_errors": 0})
    monkeypatch.setattr(provider, "NebiusProvider", OfflineProvider)
    monkeypatch.setattr(personal, "run_personal", recorder)
    (tmp_path / "e2").mkdir()
    (tmp_path / "e2/manifest.json").write_text(json.dumps({}))
    argv = ["run", "--experiment", "e3", "--output", str(tmp_path)]
    if filtered:
        argv.extend(["--models", "gptoss", "--policies", "event"])
    assert cli.main(argv) == 0
    kwargs = recorder.await_args.kwargs
    assert kwargs["conditions"] == ([("event", "gptoss")] if filtered else None)
    assert kwargs["reuse_dir"] == (None if filtered else tmp_path / "e2")
    assert bool(kwargs["cohort"]) is filtered


def test_rejects_no_match_and_filtered_reuse_before_provider(monkeypatch, tmp_path, capsys):
    def forbidden(**kwargs):
        pytest.fail("provider opened before configuration validation")

    monkeypatch.setattr(provider, "NebiusProvider", forbidden)
    for arguments, expected in [
        (["--models", "gptoss", "--policies", "cascade"], "match no supported"),
        (["--models", "gptoss", "--reuse", "some-dir"], "incompatible with --reuse"),
    ]:
        with pytest.raises(SystemExit) as exc:
            cli.main(["run", "--experiment", "e3", "--output", str(tmp_path), *arguments])
        assert exc.value.code == 2 and expected in capsys.readouterr().err
