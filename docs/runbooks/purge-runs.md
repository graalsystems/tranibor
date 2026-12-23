# The database grows: purging runs, events and transcripts

## How to know it is this

The `run_events` table dominates the database size, or the object store exceeds its quota.

```bash
kubectl -n choregos-data exec -it choregos-pg-1 -- psql choregos -c "
  select relname, pg_size_pretty(pg_total_relation_size(relid)) as size
  from pg_catalog.pg_statio_user_tables order by pg_total_relation_size(relid) desc limit 10"
```

## What we keep, and why

The platform removes what is old itself, by a rule per kind of data that is **off by default**: see
[Data retention](../deployment.md#data-retention) for the kinds, their floors and the chart values. Do not
delete rows by hand: a run's journal removed by SQL leaves no summary in the audit log.

| Data | Retention | Reason |
| :-- | :-- | :-- |
| `runs` (metadata, result) | indefinite | a ticket's history must stay readable |
| `run_events`, `events`, webhook deliveries, received events, network decisions, assistants' tool reads | the deployment's rule | large; `run_events` **is** the run's transcript |
| `cost_ledger` | indefinite | accounting |
| reports, context packs (object store) | 180 days (lifecycle) | evidence of a run |
| `audit_log` | indefinite, unless its own rule is set | audit requirement |

## Purge

1. `tranibor-admin data prune --dry-run`, with the rules set for the command, to count what would go.
2. Set the rules (`global.dataRetention`) and upgrade; the API removes in batches.
3. To give the space back to the disk, `VACUUM (FULL, ANALYZE)` the table in a maintenance window: it locks it.

## Do not purge

- `cost_ledger` and `audit_log`: the two tables one always regrets having purged.
