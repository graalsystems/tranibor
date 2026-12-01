# The ServiceNow nightly on a deployment

## What it is for

Plan workstream P1 asks for fourteen green nights in a row on a real ServiceNow instance (S80-20, S80-46). Two
nightlies count them, each proving what the other cannot (the CI one is [below](#the-ci-nightly)). This one runs
**on a deployment**, with the platform's own scheduler and secret storage, and proves the platform's path:

- a project with an internal tracker (`servicenow-nightly` on the first deployment that ran it) whose
  `schedules:` opens one work item a night, `cron: "0 3 * * *"` (UTC);
- its workflow, [`examples/servicenow-nightly/workflow.yaml`](../../examples/servicenow-nightly/workflow.yaml):
  one `job` step (ADR 0056) in the runner image, which reaches the instance only through the organisation's
  `servicenow` connector with the run's token (`search_records`, `tracker_create_item`, `tracker_fetch_item`);
- the connector of the `servicenow` plugin, configured as its procedure says: the integration user's password
  (or the OAuth client secret) is sealed in the organisation's store and never leaves it;
- a triage project created from the plugin's template (`itsm-incident-triage`), which the procedure's
  Business Rule tells of the incident as soon as it is filed (its echo guard must let an insert by the
  integration user through:
  `current.operation() == 'insert' || gs.getUserName() != 'choregos.integration'`), and whose queue poll
  picks it up anyway if the delivery is lost. The job cannot tell the two apart: the triage project's work
  item says it (`initiated_by: tracker:plugin:…` or `tracker:sync`).

Each night the job files an incident in the Service Desk queue, then reads it back every 45 s for at most
30 minutes, and is **green** when the platform's write-back is on the incident: its status note (the poll opened
a work item), `Triage to review` in that note (the agent's run ended), the state `In Progress` and the review's
approval request. It is **red** otherwise, or when any call fails.

The governed apply step (a person settles the review, another approves the write) is not played at night: it
needs two people signed in. Each night therefore leaves one work item waiting for its review in the triage
project and one incident `In Progress` on the instance; settle or ignore them.

## How to know it is this

The nightly's work item, in the nightly project, ends in **Red** (`declined`) instead of **Green**. Read it in the
console (the project's work items, key `<PREFIX>-nightly-<yyyymmddThhmm>Z`) or through the API:

```bash
GET /api/v1/projects/{id}/work-items          # the night's item: state green or red
GET /api/v1/work-items/{id}                   # current_run, failure
```

The run's result says why: its `summary` (`GREEN: …` or `RED: …`) and its measured facts (`incident`,
`s_opened`, `s_triaged`, `s_in_progress`, `s_review_asked`, seconds after the job started).

| `RED:` says | It means |
| :-- | :-- |
| `search_records answered …` / `tracker_create_item answered …` with an HTML or connection error | the instance is hibernating or gone (below), or its credentials changed |
| `tracker_create_item answered 202` or no `key` | `tracker_create_item` is no longer `allowed` for the nightly project's group: it was proposed for approval |
| `no Service Desk group on the instance` | the instance was reset or replaced |
| `reached only [...]` | the incident was filed, the triage side did not answer in 30 minutes: read the triage project's work item for that incident (its run, the poll, the model budget) |

## A Personal Developer Instance

A PDI hibernates when it is not used and is reclaimed after some days without use. Whether REST traffic counts
as use is not documented: the nightly and the triage project's poll call the instance every night and every
minute, and that is **not known to keep it awake**. Hibernating, the instance answers with a page instead of
JSON and the night is red. Wake it from the developer site and run the night again.

Reclaimed, the instance's name answers nothing or belongs to someone else: every night is red. A new instance
needs the plugin's procedure again (the integration user, its role, `snc_basic_auth_api_access`), then the
connector's `base_url` and secret, and nothing else: the projects and the schedule stay.

## Commands

- Run the night now: open a work item in the nightly project with the workflow `servicenow-nightly` (the
  console, or `POST /api/v1/projects/{id}/work-items`), or set the schedule's cron a few minutes ahead and back.
- Check the write is still allowed:
  `GET /api/v1/orgs/{org}/connectors/servicenow` → operation `tracker_create_item`, `policy: allowed`,
  `groups` holding the nightly project's group.
- Rotate the instance's credential: the procedure's page on the instance, then
  `PUT /api/v1/orgs/{org}/connectors/servicenow/secrets/password`; the server's pod rolls on its own.

## The CI nightly

The repository's `nightly` workflow has a `servicenow-live` job (S80-50): it runs the plugin's own live suite
(`plugins/servicenow/server/tests/live` of the agents repository, at the commit that published the server image)
and the core's `tests/live/test_servicenow_live.py` through the published server image, on the instance, then
the core's built-in tracker (`tests/live/test_servicenow_tracker_live.py`, ADR 0228) straight to the instance,
without the server. It proves the server, the core's `tracker/plugin` adapter and its built-in
`tracker/servicenow` adapter against a real instance every night; it does not
prove the platform's path (the poll, the agent, the write-back), which the deployment's nightly does.

- Its credentials are repository secrets: `TRANIBOR_LIVE_SERVICENOW_URL`, `TRANIBOR_LIVE_SERVICENOW_USERNAME`,
  `TRANIBOR_LIVE_SERVICENOW_PASSWORD`. The user is **not** the deployment's `choregos.integration` (its
  password is sealed in the connector; resetting it for CI would turn the deployment's nights red) but a second
  user, `choregos.ci`, built by the same procedure: web service access only, internal integration user, the
  roles `choregos_integration`, `snc_basic_auth_api_access` and `sn_change_read`, nothing else. No cleanup
  user: the run leaves its incidents resolved and its change canceled, titled `[choregos-live <run>]`, and the
  request item test skips.
- Both suites file in the group **`Tranibor CI`** (`TRANIBOR_LIVE_SERVICENOW_GROUP` in the job), never in the
  Service Desk that this page's triage project watches: that project opened the CI's incidents as work items,
  and its first state mirror reopened them one second after the suite resolved them (the agents repository's #66).
  The group holds one member, so that a change's group approval waits in Assess (empty, the change model
  approves it at once). A new instance: create the group with one member, as the instance's admin.
- It **skips**, the reason named in the job's summary and a warning, in two cases only: `secrets-absent` (one
  of the three secrets is not set) and `instance-hibernating` (the instance answered a redirect or an HTML page
  to the integration user instead of JSON). A skipped night is not a green night. Anything else is red and
  reaches the night's alert issue: an instance that does not answer, a wrong password (`401`), a failed test.
- **OAuth for the built-in tracker** (optional secrets `TRANIBOR_LIVE_SERVICENOW_CLIENT_ID` and
  `_CLIENT_SECRET`). Unset, `test_an_incident_carried_by_oauth_client_credentials` skips and says so; set, it
  carries an incident by OAuth client credentials as the same CI user. To make the client, as the instance's
  admin: *System OAuth → Application Registry → New*, an **OAuth Client** whose **Inbound Grant Type** is
  **Client Credentials** and whose **OAuth Application User** is the CI user (never the deployment's user, nor
  admin); save, then read its **Client ID** and **Client Secret**. The system property
  `glide.oauth.inbound.client.credential.grant_type.enabled` must be `true` (the plugin's procedure set it on
  the first instance; without it `/oauth_token.do` answers `401 access_denied`). Then
  `gh secret set TRANIBOR_LIVE_SERVICENOW_CLIENT_ID` and `gh secret set TRANIBOR_LIVE_SERVICENOW_CLIENT_SECRET`
  (each reads the value from the prompt, never the command line), and run the job alone. Both secrets are set
  (the CI user's OAuth client `Tranibor CI`, `default_grant_type = client_credentials`, built on the instance
  2026-11-30): the field the Table API must set is `oauth_entity.default_grant_type`, not `inbound_grant_type`,
  and the token endpoint answers `401` for a minute after the entity is created or changed, then `200`.
- **A request item, ordered from the catalog** (`test_a_request_item_ordered_from_the_catalog`). The integration
  user cannot file a request item through the Table API (its insert is refused, 403 `ACL Exception Insert
  Failed`): it orders one, as a person does, through the Service Catalog API
  (`POST /api/sn_sc/servicecatalog/items/<sys_id>/order_now`), then the tracker reads the item, finds it in the
  group's poll, moves it to `Work in Progress` with a work note and closes it `Closed Complete`. The job names
  the item by its sys_id (`TRANIBOR_LIVE_SERVICENOW_CATALOG_ITEM`, not a credential); unset, the test skips and
  says so. What the instance holds for it (made by its admin on 2026-11-30, each step measured there):
  - the item **`Tranibor CI request`**: catalog **Service Catalog**, category **Services**, no flow, no workflow,
    price 0, no variables, **Fulfillment group** `Tranibor CI`, available to everyone;
  - its execution plan **`Tranibor CI - no tasks`**, empty: without it the instance's `DEFAULT` plan files two
    catalog tasks (`Assess or Scope Task` for Software, `Provide requested service` for Field Services) at
    each order;
  - the Business Rule **`Tranibor CI - request item group`** (`sc_req_item`, before insert, this item only): the
    request item takes the item's fulfilment group. The instance does not do it by itself (the item's request
    items were filed without a group), and the CI user may not write a request item's group;
  - the Business Rule **`Tranibor CI - request item stage`** (`sc_req_item`, before update, this item only, the
    state changing to `Closed Complete`): the stage becomes `complete`, so that the instance's own `Close Parent
    if Required` closes the request (`REQ…`). Without a flow nothing moves the stage, and the request stayed
    open after its only item closed.

  A new instance: make the four, then write the item's sys_id in the job. A `403` on the order is the item's
  **Available for**; the test failing on the poll is the group rule.
- **A request item, filed by an admin** (`test_a_request_item_is_carried_when_an_admin_files_it`), by hand only:
  it needs an admin, read from the optional `TRANIBOR_LIVE_SERVICENOW_CLEANUP_USERNAME` and `_PASSWORD`; unset,
  it skips. The admin password is never a repository secret (too broad for CI): run the test by hand with the
  admin supplied out of band (proven once, 2026-11-30, RITM0010022).
- Run it alone: `gh workflow run nightly.yml -f job=servicenow-live` (the other jobs are left out).
- Rotate its password: reset `choregos.ci`'s password as the instance's admin, then
  `gh secret set TRANIBOR_LIVE_SERVICENOW_PASSWORD` from a file or the environment, never on the command line.
- A new instance: the procedure again for `choregos.ci`, then the three secrets.

## How to check it is fixed

The next night, or a work item opened by hand, ends **Green** with a summary naming the incident and the four
timings.
