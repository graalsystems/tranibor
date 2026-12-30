# SPDX-License-Identifier: Apache-2.0
"""ADR 0400: the plugin's gates that read the repository commands' results say so."""

from __future__ import annotations

from tranibor_core.gates import reads_code_checks
from tranibor_software_delivery.gates import GATES, register_gates


def test_the_two_that_read_the_tests_say_so_and_no_other() -> None:
    register_gates()
    reading = {name for name in GATES if reads_code_checks(name)}
    assert reading == {"already_fixed_proven", "coverage_delta_min"}
