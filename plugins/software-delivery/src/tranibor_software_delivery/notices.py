# SPDX-License-Identifier: Apache-2.0
"""What a release train that drains announces to its project (ADR 0294 §3, ADR 0302): the events stay
declared as long as the workflow that sends them is registered."""

from __future__ import annotations

from typing import Final

from tranibor_core.notice_events import declare_notice_event

APPROVAL_REQUESTED: Final = "release.approval_requested"
DEPLOYED: Final = "release.deployed"
ROLLED_BACK: Final = "release.rolled_back"
TERRAFORM_FAILED: Final = "release.terraform_failed"


def declare_notice_events() -> None:
    declare_notice_event(APPROVAL_REQUESTED, "A release waits for an approval")
    declare_notice_event(DEPLOYED, "A release is deployed")
    declare_notice_event(ROLLED_BACK, "A release is rolled back")
    declare_notice_event(TERRAFORM_FAILED, "A Terraform apply failed")
