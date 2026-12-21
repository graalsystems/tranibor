#!/usr/bin/env bash
# helm in an agent workspace: its offline commands only (LEARNING-72/73).
# An agent that changes a chart renders and lints it before it pushes; nothing it runs here installs,
# upgrades or deletes a release. The real binary sits outside `PATH`; the commands below render or read
# a chart on disk. Any other command (install, upgrade, uninstall, rollback, repo, registry, plugin,
# push, ...) is refused by the image's refusal shim under helm's own name, so the runner journals it as
# `shim.refused` like every refused tool (`tranibor_runner.refusal_shims`).
# The command must come first: a global flag before it (`helm --debug template`) is refused, rather than
# parsed here with flags that take values.
real=/usr/local/lib/tranibor/helm/helm
case "${1:-}" in
  template | lint | show | version | help | --help | -h)
    exec "$real" "$@"
    ;;
esac
printf 'helm runs here for `helm template`, `helm lint`, `helm show` and `helm version` only, offline.\n' >&2
exec /usr/local/lib/tranibor/refused/helm "$@"
