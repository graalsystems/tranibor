# SPDX-License-Identifier: Apache-2.0
"""Ask's `make` task (ADR 0309 §5, S97-08): the job that runs a script on the discussion's files.

`tranibor-make` is the command of the job step of `plugins/ask/workflows/make.yaml` (ADR 0056). It runs the
script the person confirmed on the files handed to the work item, in a directory of its own, with an
environment that holds no credential, and reports in `made` what the script wrote and what it read. It runs
only in its job image: the API and the workers never import it."""
