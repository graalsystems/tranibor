"""The time zone an installation writes in the schedules of the project it creates (S112-28, for S112-24)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from tranibor_api.services.schedule_windows import with_time_zone
from tranibor_contracts import ScheduleConfig


def test_only_a_schedule_that_names_no_zone_takes_the_installation_s() -> None:
    bare = ScheduleConfig(name="morning", cron="30 7 * * *", title="Morning")
    named = ScheduleConfig(name="close", cron="0 18 * * *", title="Close", time_zone="Australia/Sydney")

    written = with_time_zone([bare, named], "Europe/Paris")

    assert [s.time_zone for s in written] == ["Europe/Paris", "Australia/Sydney"]
    assert written[0].model_dump() == {**bare.model_dump(), "time_zone": "Europe/Paris"}
    assert bare.time_zone is None, "the template is not changed"


def test_an_unknown_zone_is_refused() -> None:
    bare = ScheduleConfig(name="morning", cron="30 7 * * *", title="Morning")

    with pytest.raises(ValidationError, match="not an IANA time zone"):
        with_time_zone([bare], "Mars/Olympus")
