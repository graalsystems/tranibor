# Restoring PostgreSQL (PITR)

## How to know it is this

Data loss, corruption, or an accidental deletion.

The recovery point and the recovery time are those of **your** PostgreSQL: measure them with a drill and
write them down. Nothing here promises them.

## Which procedure

The chart does not run a production PostgreSQL: it is managed by an operator or a cloud service, and its
backups and point-in-time restore are that tool's own. Use its procedure, and keep the steps below around it.
The embedded PostgreSQL of a single-node installation has its own runbook, `single-node-restore.md`.

| Your database | Restore with |
|---|---|
| CloudNativePG | a new `Cluster` with `bootstrap.recovery` (example below) |
| Zalando postgres-operator (Spilo, WAL-G) | a new `postgresql` resource with a `clone` section and a `timestamp` |
| Managed service (RDS, Cloud SQL, Azure Database) | its point-in-time restore, into a new instance |

**Always restore into a new database server, never over the existing one.**

## Before restoring

1. **Stop the writes**: scale the API and every worker to zero. Stop Temporal too when its databases live in
   the same PostgreSQL.
2. **Note the restore instant** (just before the incident), in UTC, with its time zone.
3. **Check that a backup covers that instant**, with your tool.
4. **Have the site's secrets at hand**, unchanged: the key that seals connector secrets and the Temporal
   payload keys. Without them the database comes back, not what it seals.

## Example: CloudNativePG

```yaml
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata:
  name: choregos-pg-restore
spec:
  instances: 3
  bootstrap:
    recovery:
      source: choregos-pg
      recoveryTarget:
        targetTime: "2026-09-19 02:15:00+00"   # the instant noted above
  externalClusters:
    - name: choregos-pg
      barmanObjectStore:
        destinationPath: s3://choregos-backups/choregos-pg
        # `serverName` is the name of the ORIGINAL cluster. Without it, CNPG looks for the
        # backup under the new cluster's name and answers "no target backup found", with
        # an object store that is nonetheless full. Verified by restoring for real.
        serverName: choregos-pg
        s3Credentials:
          accessKeyId: { name: choregos-backup, key: access-key-id }
          secretAccessKey: { name: choregos-backup, key: secret-access-key }
```

## Switch over

1. Check the restored content **before** switching:
   ```bash
   psql "$RESTORED_DATABASE_URL" -c "select count(*), max(created_at) from work_items"
   ```
2. Point the chart at the new server (`global.database.host` and `passwordSecret`, and those of the embedded
   Temporal and model gateway when they use it) and upgrade the release.
3. Bring the model gateway and Temporal back, then the API and the workers.

## Check it is fixed

- `/readyz` answers, the front shows the projects.
- Temporal workflows resume. When Temporal keeps its state in the same PostgreSQL, it comes back to the same
  instant; otherwise restore it to that instant (`temporal-backup.md`).
- **Beware**: runs in flight at the restore point will be replayed; idempotence (ADR-0008)
  avoids the double cost.

## Drill

Restore into a throwaway server at least once a quarter, compare the counts, and record how long it took.
Nothing in the chart does it for you: an untested backup is not a backup.
