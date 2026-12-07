"""Fixtures of the subscription suites (S89-40): the API's own (the testkit's), and the kits of its suite.

The API suite's kits (`apps/api/tests/kits`) hold the machine of a person's runner as the door sees one
(enrolment, approval, a poll, an opened offer). They are a package of that suite, not an installed one: they
are loaded here once under the name `api_kits` (their relative imports follow), so that this suite plays the
runner with the same code and puts nothing of that suite on the path.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from tranibor_testkit.api import *  # noqa: F403 - the suite's fixtures
from tranibor_testkit.api import login  # noqa: F401

KITS = Path(__file__).resolve().parents[2] / "apps" / "api" / "tests" / "kits"
if "api_kits" not in sys.modules:
    _spec = importlib.util.spec_from_file_location(
        "api_kits", KITS / "__init__.py", submodule_search_locations=[str(KITS)]
    )
    assert _spec is not None and _spec.loader is not None
    _package = importlib.util.module_from_spec(_spec)
    sys.modules["api_kits"] = _package
    _spec.loader.exec_module(_package)
