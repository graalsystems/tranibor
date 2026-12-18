# SPDX-License-Identifier: Apache-2.0
"""`tranibor-make` runs the confirmed script on the handed files, keeps what it wrote in `out/`, and reports
what it made and read; the script never sees the runner's environment (ADR 0309 §5, S97-08)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from tranibor_core import make as shared
from tranibor_make import cli

CSV = "team,month,revenue,cost\nNorth,2026-10,1200,700\nNorth,2026-11,1500,800\nSouth,2026-10,900,950\n"

DECK = """
import csv
from pathlib import Path
from pptx import Presentation
rows = list(csv.DictReader(open("inputs/margins.csv", encoding="utf-8")))
margin = sum(int(r["revenue"]) - int(r["cost"]) for r in rows)
deck = Presentation()
slide = deck.slides.add_slide(deck.slide_layouts[1])
slide.shapes.title.text = "Margin by team"
slide.placeholders[1].text = f"Total margin: {margin}"
deck.save("out/margins.pptx")
Path("out/margins.html").write_text(f"<!doctype html><title>Margins</title><p>{margin}</p>", encoding="utf-8")
"""


def _workspace(tmp_path: Path, script: str, *, inputs: dict[str, bytes] | None = None) -> Path:
    run = tmp_path / ".tranibor"
    (run / "inputs").mkdir(parents=True)
    (run / "fields.json").write_text(json.dumps({"question": "A deck of the margins", "script": script}))
    for name, data in (inputs if inputs is not None else {"margins.csv": CSV.encode()}).items():
        (run / "inputs" / name).write_bytes(data)
    return tmp_path


def _made(workspace: Path) -> dict[str, object]:
    document = json.loads((workspace / ".tranibor" / "job.json").read_text())
    made = document["outputs"]["made"]
    assert isinstance(made, dict)
    return made


def test_a_script_makes_a_deck_and_a_page_from_a_handed_file(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, DECK)
    assert cli.main(["--workspace", str(workspace), "--python", sys.executable]) == 0
    made = _made(workspace)
    assert made["status"] == "made" and made["error"] is None and made["exit_code"] == 0
    names = {f["name"]: f for f in made["files"]}  # type: ignore[attr-defined]
    assert set(names) == {"margins.pptx", "margins.html"}
    assert names["margins.pptx"]["type"] == "pptx" and names["margins.html"]["type"] == "html"
    stored = workspace / ".tranibor" / "outputs"
    assert cli.digest((stored / "margins.pptx").read_bytes()) == names["margins.pptx"]["digest"]
    assert "1150" in (stored / "margins.html").read_text()
    assert made["inputs"] == [{"name": "margins.csv", "digest": cli.digest(CSV.encode()), "size": len(CSV)}]
    assert made["script_digest"] == cli.digest(DECK.encode())


def test_the_script_sees_no_variable_of_the_runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_RUN_TOKEN", "run-token-of-the-job")  # gitleaks:allow
    monkeypatch.setenv("TRANIBOR_API_URL", "http://api.invalid/internal")
    script = "import os, json\nopen('out/env.csv', 'w').write('name\\n' + '\\n'.join(sorted(os.environ)))\n"
    workspace = _workspace(tmp_path, script)
    assert cli.main(["--workspace", str(workspace), "--python", sys.executable]) == 0
    seen = (workspace / ".tranibor" / "outputs" / "env.csv").read_text().splitlines()[1:]
    # What the command names, and what Python adds itself when it coerces a C locale: nothing of the runner's.
    assert set(seen) <= {*cli._environment(workspace), "LC_CTYPE"}, seen
    assert "run-token-of-the-job" not in (workspace / ".tranibor" / "outputs" / "env.csv").read_text()


def test_a_script_that_fails_is_a_make_that_says_so(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, "open('inputs/missing.csv')\n")
    assert cli.main(["--workspace", str(workspace), "--python", sys.executable]) == 0, "the job reported it"
    made = _made(workspace)
    assert made["status"] == "failed" and made["files"] == []
    assert "FileNotFoundError" in str(made["error"]) and "inputs/: margins.csv" in str(made["error"])
    assert made["exit_code"] == 1


def test_a_script_that_writes_files_it_should_not_has_them_refused(tmp_path: Path) -> None:
    script = (
        "open('out/run.sh', 'w').write('echo')\n"
        "open('out/made.csv', 'w').write('a')\n"
        "open('out/ok.csv', 'w').write('a\\n1')\n"
        "open('out/empty.csv', 'w').write('')\n"
    )
    workspace = _workspace(tmp_path, script)
    cli.main(["--workspace", str(workspace), "--python", sys.executable])
    made = _made(workspace)
    assert [f["name"] for f in made["files"]] == ["ok.csv"]  # type: ignore[attr-defined]
    refused = " ".join(made["refused"])  # type: ignore[arg-type]
    assert "run.sh" in refused and "made.csv" in refused and "empty.csv" in refused
    assert not (workspace / ".tranibor" / "outputs" / "run.sh").exists()


def test_a_script_that_writes_nothing_or_runs_too_long_made_nothing(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, "print('hello')\n")
    cli.main(["--workspace", str(workspace), "--python", sys.executable])
    assert "wrote nothing" in str(_made(workspace)["error"])
    other = _workspace(tmp_path / "slow", "import time\ntime.sleep(5)\n")
    cli.main(["--workspace", str(other), "--python", sys.executable, "--timeout", "1"])
    made = _made(other)
    assert made["exit_code"] == 124 and "stopped" in str(made["error"])


def test_a_make_without_a_script_stops_the_job(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, "")
    assert cli.main(["--workspace", str(workspace)]) == 2
    assert "no `script`" in json.loads((workspace / ".tranibor" / "job.json").read_text())["summary"]


def test_the_program_and_the_platform_agree_on_what_a_make_delivers() -> None:
    assert set(cli.MADE_TYPES.values()) == shared.MADE_TYPES
    assert (cli.MAX_MADE, cli.MAX_MADE_BYTES, cli.MAX_PAGE_BYTES) == (
        shared.MAX_MADE,
        shared.MAX_MADE_BYTES,
        shared.MAX_PAGE_BYTES,
    )
    assert cli.MADE == shared.MADE and cli.ERROR_CHARS == shared.ERROR_CHARS
    assert cli.DEFAULT_TIMEOUT_S < shared.MAX_MINUTES * 60, "the script stops before its step does"


# -- a recipe's parameters (ADR 0334 §5, S102-05) -----------------------------------------------------------

PARAMETERS = {
    "type": "object",
    "properties": {
        "since": {"type": "string", "format": "date"},
        "mapping": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"category": {"type": "string"}, "kind": {"type": "string"}},
                "required": ["category", "kind"],
            },
        },
    },
    "required": ["since"],
}
VALUES = {"since": "2026-12-01", "mapping": [{"category": "fuel", "kind": "travel"}]}
READS_PARAMS = """
import json
values = json.load(open("params.json", encoding="utf-8"))
rows = "".join(f"<li>{r['category']}: {r['kind']}</li>" for r in values["mapping"])
page = f"<!doctype html><title>Week</title><p>{values['since']}</p>{rows}"
open("out/week.html", "w", encoding="utf-8").write(page)
"""


def _with_params(tmp_path: Path, params: object, parameters: object = PARAMETERS) -> Path:
    workspace = _workspace(tmp_path, READS_PARAMS, inputs={})
    fields = tmp_path / ".tranibor" / "fields.json"
    document = json.loads(fields.read_text())
    fields.write_text(json.dumps({**document, "parameters": parameters, "params": params}))
    return workspace


def test_the_values_are_written_to_params_json_beside_the_script(tmp_path: Path) -> None:
    workspace = _with_params(tmp_path, VALUES)
    assert cli.main(["--workspace", str(workspace), "--python", sys.executable]) == 0
    made = _made(workspace)
    assert made["status"] == "made", made["error"]
    written = workspace / ".tranibor" / "make" / cli.PARAMS_FILE
    assert json.loads(written.read_text()) == VALUES
    page = (workspace / ".tranibor" / "outputs" / "week.html").read_text()
    assert "2026-12-01" in page and "fuel: travel" in page
    assert made["script_digest"] == cli.digest(READS_PARAMS.encode()), "the values are not the script"


@pytest.mark.parametrize(
    ("params", "said"),
    [
        ({"mapping": []}, "`since` is required"),
        ({**VALUES, "mapping": [{"category": "fuel", "kind": "travel"}] * 201}, "201 rows, and at most 200"),
        ({**VALUES, "mapping": [{"category": "fuel"}]}, "row 1: `kind` is required"),
        ({**VALUES, "since": "someday"}, "`since` is a date"),
        ({**VALUES, "other": 1}, "`other` is not declared"),
    ],
)
def test_values_that_do_not_fit_are_refused_and_the_script_never_runs(
    tmp_path: Path, params: object, said: str
) -> None:
    workspace = _with_params(tmp_path, params)
    assert cli.main(["--workspace", str(workspace), "--python", sys.executable]) == 0
    made = _made(workspace)
    assert made["status"] == "failed" and made["exit_code"] is None
    assert "parameters are refused" in str(made["error"]) and said in str(made["error"])
    assert not (workspace / ".tranibor" / "make" / cli.PARAMS_FILE).exists()


def test_a_table_of_more_than_eight_columns_is_refused(tmp_path: Path) -> None:
    wide = {
        "type": "object",
        "properties": {
            "mapping": {
                "type": "array",
                "items": {"type": "object", "properties": {f"c{i}": {"type": "string"} for i in range(9)}},
            }
        },
    }
    workspace = _with_params(tmp_path, {"mapping": []}, wide)
    cli.main(["--workspace", str(workspace), "--python", sys.executable])
    assert "at most 8 columns" in str(_made(workspace)["error"])


def test_values_without_parameters_are_refused_and_none_writes_no_file(tmp_path: Path) -> None:
    workspace = _with_params(tmp_path, VALUES, None)
    cli.main(["--workspace", str(workspace), "--python", sys.executable])
    assert "declares no parameters" in str(_made(workspace)["error"])
    plain = _workspace(tmp_path / "plain", DECK)
    cli.main(["--workspace", str(plain), "--python", sys.executable])
    assert not (plain / ".tranibor" / "make" / cli.PARAMS_FILE).exists()


def test_the_job_and_the_platform_agree_on_the_parameters_bounds() -> None:
    from tranibor_core import recipe_parameters as declared

    assert cli.PARAMS_FILE == declared.PARAMS_FILE == shared.PARAMS_FILE
    assert (cli.MAX_PARAMETERS, cli.MAX_COLUMNS, cli.MAX_ROWS, cli.MAX_LIST_ITEMS) == (
        declared.MAX_PARAMETERS,
        declared.MAX_COLUMNS,
        declared.MAX_ROWS,
        declared.MAX_LIST_ITEMS,
    )
    read = declared.read_parameters(PARAMETERS)
    for values in (VALUES, {"mapping": []}, {**VALUES, "since": "someday"}, {**VALUES, "x": 1}):
        assert (cli.params_problem(PARAMETERS, values) is None) == (
            declared.params_problem(read, values) is None
        )
