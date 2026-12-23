"""Data retention in the chart (ADR 0358): by default nothing is rendered and nothing is removed; a rule that
is set reaches the API, which reads it back; a rule below its floor is refused at render time.

Each test renders the chart with `helm template`.
"""

from __future__ import annotations

import shutil

import pytest

from .test_audit_export_chart import api_env, render

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")

PREFIXES = ("TRANIBOR_DATA_RETENTION", "TRANIBOR_DATA_COMPACTION")


def test_by_default_nothing_is_rendered() -> None:
    assert not [name for name in api_env() if name.startswith(PREFIXES)]


def test_the_api_reads_back_the_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import Settings
    from tranibor_api.services.data_retention import rules_from

    env = api_env(
        "global.dataRetention.runDetailDays=90",
        "global.dataRetention.eventsDays=180",
        "global.dataRetention.webhookDays=30",
        "global.dataRetention.receivedEventsDays=91",
        "global.dataRetention.networkDecisionsDays=92",
        "global.dataRetention.assistantReadsDays=93",
        "global.dataRetention.batch=500",
        "global.dataRetention.intervalSeconds=600",
        "global.dataRetention.compaction.enabled=true",
        "global.dataRetention.compaction.afterHours=48",
    )
    for name, entry in env.items():
        if name.startswith(PREFIXES):
            monkeypatch.setenv(name, entry["value"])
    settings = Settings()
    assert rules_from(settings) == {
        "run_detail": 90,
        "events": 180,
        "webhook_deliveries": 30,
        "received_events": 91,
        "network_decisions": 92,
        "assistant_reads": 93,
    }
    assert settings.data_compaction and settings.data_compaction_after_hours == 48
    assert (settings.data_retention_batch, settings.data_retention_interval_s) == (500, 600)


def test_a_rule_below_its_floor_is_refused_at_render_time() -> None:
    done = render("global.dataRetention.runDetailDays=7")
    assert done.returncode != 0
    assert "below the floor of 30 days" in done.stderr


def test_extra_variables_may_not_set_a_rendered_name_twice() -> None:
    done = render(
        "global.dataRetention.eventsDays=180",
        "global.extraEnv[0].name=TRANIBOR_DATA_RETENTION_EVENTS_DAYS",
        "global.extraEnv[0].value=1",
    )
    assert done.returncode != 0
    assert "use global.dataRetention instead" in done.stderr
