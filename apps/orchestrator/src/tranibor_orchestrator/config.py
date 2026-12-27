# SPDX-License-Identifier: Apache-2.0
"""Configuration des workers Temporal."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from tranibor_core.dns_policy import UPSTREAM, DnsPolicy
from tranibor_core.images import check_image_map, parse_version
from tranibor_core.production import FAKES_VARIABLE, refuse_fakes_in_production
from tranibor_core.publishing import PUBLISHING

QUEUE_ORCHESTRATOR = "orchestrator"
QUEUE_EXECUTOR = "executor"
QUEUE_TRACKER = "tracker"
QUEUE_MEMORY = "memory"
ALL_QUEUES = (QUEUE_ORCHESTRATOR, QUEUE_EXECUTOR, QUEUE_TRACKER, QUEUE_MEMORY)


class OrchestratorSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRANIBOR_", env_file=".env", extra="ignore")

    #: The deployment's environment, the API's `TRANIBOR_ENV` (the chart's `global.environment`):
    #: `staging` and `prod` are production, where the workers refuse the fakes (S80-03) and the
    #: runners they start are told where they run.
    env: Literal["dev", "staging", "prod", "personal", "test"] = "dev"
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    fakes: bool = Field(default=False, validation_alias="TRANIBOR_FAKES")
    api_url: str = "http://localhost:8000"
    # The URL the AGENTS call back, from inside the cluster. It is not the public URL: a pod does
    # not resolve an ingress's name, and the runner died on "Name or service not known" with no
    # message naming the URL. It had existed here from the start and was read nowhere: the
    # callbacks took `api_url`.
    internal_api_url: str = "http://localhost:8000"
    #: Where a run placed on a person's own runner calls back (`TRANIBOR_RUNNER_API_URL`, ADR 0262 §12): a
    #: run door, reached from that person's network. A hosted deployment that serves personal runners sets
    #: it (the chart's `global.outposts.personalRunners`), so that the cluster's own address above stays what
    #: the platform's pods call and is never offered to a laptop. Empty: the address above, which is right
    #: where the two are one (a personal installation's `runs` network, ADR 0242).
    runner_api_url: str = ""
    gateway_url: str = "http://localhost:4000"
    gateway_type: str = "litellm"
    #: The memory (Ecphoria). The chart has always passed it (`TRANIBOR_MEMORY_URL` of
    #: `commonEnv`) and this setting did not exist: `extra="ignore"` swallowed it in silence, and
    #: the memory's MCP URL was built by `gateway_url.replace("4000", "8432")`. The replacement
    #: only holds if the gateway and the memory share a host. On the dev tenant, the gateway is
    #: `http://litellm:4000`: the memory became `http://litellm:8432`, a closed port on the right
    #: host for the wrong service. Measured on 2026-09-27: no answer in eight seconds, where
    #: `http://ecphoria:8432/mcp` answers 401 in nine milliseconds.
    memory_url: str = "http://localhost:8432"
    #: The address of the tool catalogue's MCP server, as the agent sees it. It is LOCAL to the
    #: agent pod, and the runner itself serves it on every executor (`runner/local_tools.py`, which
    #: starts the server if nothing answers); Tekton's former `tranibor-tools` sidecar is gone with
    #: the Task it was in (S87-05).
    tools_mcp_url: str = "http://localhost:7777/mcp"
    runner_image: str = PUBLISHING.image_name("runner") + ":1.0.0"
    #: The images a job step may name (ADR 0056), as JSON in `TRANIBOR_JOB_IMAGES`: name → reference,
    #: pinned by digest. A workflow names an image, never pulls one: the operator decides what runs.
    #: Each is built FROM the runner image — the runner is what runs the job's command.
    job_images: dict[str, str] = {}
    #: The images an agent written in code may name (ADR 0063), as JSON in `TRANIBOR_AGENT_IMAGES`:
    #: same rules as `job_images`, and the same variable the API validates a version against.
    agent_images: dict[str, str] = {}
    #: The oldest runner a job image may carry (`TRANIBOR_JOB_IMAGE_MIN_RUNNER_VERSION`, e.g. `0.23.0`),
    #: read from the image's tag; empty (the default) checks nothing. A step on an older image stops
    #: with `job_image_too_old` rather than crash on an input its runner cannot read (#1431).
    job_image_min_runner_version: str = ""
    #: Where a hosted agent's pod pulls its image from (ADR 0080), as JSON in `TRANIBOR_HOSTED_IMAGE_MIRRORS`:
    #: registry or repository prefix -> its mirror, the plugin servers' rule (S80-20). The publication's
    #: checks (allowlist, digest, signature) stay on the declared reference; only the pull is mirrored,
    #: and the digest pins it. For a cluster that admits only its own registry.
    hosted_image_mirrors: dict[str, str] = {}
    #: A reference without `@sha256:` stops the worker at start-up (`TRANIBOR_REQUIRE_IMAGE_DIGEST`).
    require_image_digest: bool = False
    #: The services of the catalogue this deployment starts beside a step whose project declares them
    #: (ADR 0312 §2), as JSON in `TRANIBOR_SANDBOX_SERVICE_IMAGES`: name -> the repository its pod pulls, the
    #: deployment's registry proxy, without tag (the tag is the declared version). Empty: none is offered.
    sandbox_service_images: dict[str, str] = {}
    #: Each service's CPU and memory, requests equal to limits (`TRANIBOR_SANDBOX_SERVICE_CPU`, `..._MEMORY`).
    sandbox_service_cpu: str = "500m"
    sandbox_service_memory: str = "512Mi"
    executor_kind: str = "agent_sandbox"
    # Variables passed to EVERY agent pod (JSON in `TRANIBOR_RUNNER_ENV`). What is secret has no
    # business here: `TRANIBOR_RUNNER_ENV_SECRETS` lists secrets, which the executor mounts by
    # reference.
    runner_env: dict[str, str] = {}
    runner_namespace_pattern: str = "proj-{slug}-runners"
    #: The namespace the platform runs in, which provisioning opens to the runners and binds the executor
    #: Role to (`gitops.py`). The chart sets its release namespace; the default is `infra/platform`'s.
    platform_namespace: str = "choregos-system"
    #: The cluster's resolver, which a project namespace's policies open (`gitops.py`, #2277): the chart's
    #: `networkPolicies.dns`, as JSON in `TRANIBOR_DNS_POLICY`, the same value the API reads. Unset:
    #: `kube-system`, UDP 53.
    dns_policy: DnsPolicy = UPSTREAM
    #: The deployment's pull secrets, comma-separated (`TRANIBOR_RUNNER_IMAGE_PULL_SECRETS`, the chart's
    #: `global.imagePullSecrets`): the `k8s_job` executor names them in each runner pod, and provisioning on
    #: each project's runners service accounts (`gitops.py`, #1173).
    runner_image_pull_secrets: str = ""
    # The proxy an agent pod goes out through (`HTTP_PROXY`/`HTTPS_PROXY`), with `{namespace}` for
    # the runners' one: provisioning deploys a Squid there whose allowlist is the project policy's.
    # Empty: no proxy, as on the local bench, whose namespace has neither NetworkPolicy nor proxy.
    runner_egress_proxy: str = ""
    #: `run`: the runner presents its run id and run token to the egress proxy as proxy credentials
    #: (ADR 0070): the per-run `tranibor-egress` proxy of the chart sets it. Empty: no credentials.
    runner_egress_auth: str = ""
    #: Hosts no run of this deployment may reach (comma-separated host patterns, ADR 0070): the same
    #: value as the API's `TRANIBOR_NETWORK_INSTANCE_DENY`.
    network_instance_deny: str = ""
    # This proxy's image; empty: the one `gitops.py` knows. To pin by digest where Kyverno
    # requires it.
    egress_image: str = ""
    # The `RuntimeClass` of EVERY agent pod: what the cluster offers. Empty: the cluster's default
    # runtime. A cluster that has gVisor or Kata says so here once, rather than project by project. A
    # policy's `sandbox.runtime: gvisor` or `kata` runs under it only when it is of that family, and is
    # refused at the run's start otherwise (`tranibor_core.runtime_class`, #2349).
    runner_runtime_class: str = ""
    #: Where every run's agent runs (ADR 0146, `tranibor_core.agent_isolation`), the chart's
    #: `global.runner.agentIsolation`: `process`, the runner's child, or `container`, a container of its
    #: own that the executor starts; one that cannot refuses the run. `TRANIBOR_RUNNER_AGENT_ISOLATION`,
    #: the same variable the runner and the API read.
    runner_agent_isolation: Literal["process", "container"] = "process"
    #: The named opt-out of ADR 0222: in `staging` and `prod` a run whose agent would share the runner's
    #: container (`process`) is refused unless this holds `none-accepted`. `TRANIBOR_AGENT_ISOLATION`, the
    #: chart's `global.runner.acceptUnisolatedAgent`; any other word is refused at start.
    agent_isolation: Literal["", "none-accepted"] = ""
    #: Below this reservation (USD), a stage does not start: its key would be refused at its first
    #: model call (ADR 0047, S27-02). `TRANIBOR_MIN_RUN_RESERVATION_USD`.
    min_run_reservation_usd: float = Field(default=0.01, ge=0)
    #: The most a retry may be reserved after the runner's guard stopped a stage that had done its work
    #: (ADR 0287): the retry gets what a normal attempt of the stage is allotted, up to this. Once per stage
    #: and work item. `TRANIBOR_GUARD_RETRY_RESERVE_MAX_USD`.
    guard_retry_reserve_max_usd: float = Field(default=5.0, ge=0)

    #: The deployment's kill switch for context reduction (ADR 0055): `off` turns rtk and headroom
    #: off for every run, whatever a policy asks. `on` (the default) lets the policy decide, and a
    #: policy without `context` reduces nothing.
    context_reduction: bool = True
    #: The deployment's DEFAULT for tool scripts (ADR 0122 §6, amended 2026-11-05): what an organisation
    #: that does not choose gets (its `tool_scripts` setting absent). Off (the default) offers its runs no
    #: tool bridge; `on` lets its ceiling and each policy decide, and a policy without `tools` offers
    #: nothing. An organisation's `enabled` or `disabled` wins over it. `TRANIBOR_TOOL_SCRIPTS`.
    tool_scripts: bool = False
    #: The deployment's hard brake on tool scripts (S57-05b): off, no run of any organisation is offered
    #: the bridge, whatever its setting says — an operator's emergency stop, and the protection of a
    #: deployment whose runner image predates the bridge. `TRANIBOR_TOOL_SCRIPTS_ALLOWED`, on by default.
    tool_scripts_allowed: bool = True

    @model_validator(mode="after")
    def _services_the_catalogue_holds(self) -> OrchestratorSettings:
        """A service the catalogue cannot start, or an image with a tag, stops the worker at start-up."""
        from tranibor_core.sandbox_services import check_images

        try:
            check_images(self.sandbox_service_images)
        except ValueError as exc:
            raise ValueError(f"TRANIBOR_SANDBOX_SERVICE_IMAGES: {exc}") from exc
        return self

    @model_validator(mode="after")
    def _images_named_by_the_operator(self) -> OrchestratorSettings:
        check_image_map("TRANIBOR_JOB_IMAGES", self.job_images, require_digest=self.require_image_digest)
        check_image_map("TRANIBOR_AGENT_IMAGES", self.agent_images, require_digest=self.require_image_digest)
        floor = self.job_image_min_runner_version.strip()
        if floor and parse_version(floor) is None:
            raise ValueError("TRANIBOR_JOB_IMAGE_MIN_RUNNER_VERSION is not a version (`0.23.0`)")
        return self

    @model_validator(mode="after")
    def _hosted_image_mirrors_are_prefixes(self) -> OrchestratorSettings:
        """A mirror that is not a prefix would lose the digest: refused at start-up, not at the first step."""
        from tranibor_adapters.oci.registry import RegistryError, check_mirrors

        try:
            check_mirrors(self.hosted_image_mirrors)
        except RegistryError as exc:
            raise ValueError(f"TRANIBOR_HOSTED_IMAGE_MIRRORS: {exc}") from exc
        return self

    def refuse_fakes_in_production(self) -> None:
        """The workers do not start on the fakes in staging and prod, nor hand them to every run
        through `TRANIBOR_RUNNER_ENV` (S80-03)."""
        refuse_fakes_in_production(environment=self.env, fakes=self.fakes, process="orchestrator's workers")
        refuse_fakes_in_production(
            environment=self.env,
            fakes=self.runner_env.get(FAKES_VARIABLE),
            process="orchestrator's workers (TRANIBOR_RUNNER_ENV gives every run the fakes)",
        )

    @property
    def callback_url(self) -> str:
        """What the runner receives in `callbacks.api_url`, without the internal API suffix."""
        return (self.internal_api_url or self.api_url).rstrip("/").removesuffix("/api/v1/internal")

    @property
    def runner_callback_url(self) -> str:
        """What a run placed on a person's runner receives in `callbacks.api_url`, without the internal API
        suffix: the run door of `runner_api_url`, else `callback_url`."""
        return self.runner_api_url.rstrip("/").removesuffix("/api/v1/internal") or self.callback_url

    @property
    def tools_sidecar_url(self) -> str:
        """The URL of the tools MCP server, announced to the agent: always, and that is correct.

        I briefly made this announcement conditional on a sidecar, believing no server existed
        under the `k8s_job` executor. That was wrong: `runner/local_tools.py` starts this server
        itself when the announced address is local and nothing answers, and its header describes
        exactly the defect I thought I had found, fixed before me. The condition therefore removed
        a TRUE announcement, and deprived the agent of its tools.

        The contract is simple, and it holds for every executor: the platform announces a local
        address, and someone serves it: a sidecar under Tekton, the runner everywhere else. A
        NON-local address is served by no one automatically: it is up to the deployment to provide
        the server, and `start_if_absent` then abstains, on purpose.
        """
        return self.tools_mcp_url

    object_store_url: str = "s3://choregos"
    public_url: str = "http://localhost:3000"
    log_level: str = "INFO"
    log_json: bool = True
    fx_usd_eur: float = 0.92
    #: How long `collect_spend` waits for the gateway to have written a run's calls, when its runner counted
    #: tokens (LiteLLM writes its spend logs in batches, a little after the call), in seconds; 0 reads once
    #: (#3069, ADR 0289 applied to runs). Past it, the runner's own count is booked, marked `estimated`.
    run_spend_readback_timeout_s: float = 30.0
    #: The pause between two reads of the run key's spend while `collect_spend` waits, in seconds.
    run_spend_readback_step_s: float = 1.5
    history_size_threshold: int = 20_000
    #: A branch's diff is kept inline, so it is bounded far lower than a file (ADR 0129 §8).
    artifact_diff_max_bytes: int = 1024 * 1024
    heartbeat_seconds: int = 60
    #: How often `await_run` looks for a run's posted result between two polls of its executor (S101-03,
    #: ADR 0328): the outcome reaches the work item within this, not within `heartbeat_seconds`. One
    #: indexed read of the run's row; `0` turns the read off and the end is seen at the executor's poll.
    #: `TRANIBOR_RUN_RESULT_POLL_SECONDS`.
    run_result_poll_seconds: float = Field(default=1.0, ge=0)
    # The tracker's fallback polling (S3-06): 0 disables the catch-up.
    reconcile_interval_seconds: int = 60
    #: How much one worker process takes on at once (S80-07a). The first was a literal in
    #: `worker.py`, the others the Temporal SDK's silent defaults; the defaults are those same values,
    #: so a deployment that sets nothing behaves as before.
    #: `TRANIBOR_WORKER_MAX_CONCURRENT_ACTIVITIES`, and so on.
    worker_max_concurrent_activities: int = Field(default=20, ge=1)
    #: The runs one `executor` process follows at once, waiting or at work, on the queue of the waits
    #: (ADR 0371): apart from the activities above, which prepare, start, stop and close the runs. A run
    #: followed is a coroutine and a small read of its row, every second at work, every five in the queue.
    worker_max_concurrent_waits: int = Field(default=200, ge=1)
    worker_max_concurrent_workflow_tasks: int = Field(default=100, ge=1)
    worker_max_concurrent_local_activities: int = Field(default=100, ge=1)
    #: Workflows kept in the worker's sticky cache; `0` turns the cache off.
    worker_max_cached_workflows: int = Field(default=1000, ge=0)
    #: How long an activity waits for one of the process's pooled database connections (#2331). A
    #: worker runs more activities at once (`worker_max_concurrent_activities` on each of its queues)
    #: than its pool has connections (`TRANIBOR_DB_POOL_SIZE` + `TRANIBOR_DB_MAX_OVERFLOW`, sized for
    #: PostgreSQL's `max_connections`): when the database slows down they queue for one. The API's own
    #: wait (`TRANIBOR_DB_POOL_TIMEOUT_S`, 10 s) failed them there, each to be retried from its start.
    #: The activity's `start_to_close_timeout` still bounds the wait.
    worker_db_pool_timeout_s: int = Field(default=120, ge=1)
    #: What a worker told to stop gives its running activities before cancelling them, to be retried by
    #: another worker at once. The pod's `terminationGracePeriodSeconds` must be longer.
    worker_graceful_shutdown_s: int = Field(default=20, ge=0)


@lru_cache(maxsize=1)
def get_settings() -> OrchestratorSettings:
    return OrchestratorSettings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
