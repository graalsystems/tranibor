# Backup policy

Version 3.0, effective 2026-01-15. Owner: infrastructure team.

## Principles

Every system that holds business data is backed up, and every backup is tested by a restore. A backup that was never restored is a hope, not a backup.

## Frequency

Production databases are backed up every 4 hours. File servers are backed up every night at 01:00. Configuration repositories are mirrored continuously.

## Retention

Daily backups are retained for 30 days. Weekly backups are kept for three months.

## Restore tests

The infrastructure team restores one production database and one file share every month, on an isolated network, and records the time the restore took. A failed restore test is handled as an incident.

## Responsibilities

The infrastructure team runs the backups and the restore tests. Each application owner says which data their application needs restored first.
