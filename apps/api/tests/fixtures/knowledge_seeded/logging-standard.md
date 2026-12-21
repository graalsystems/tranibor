# Logging standard

Version 1.4, published 2021-06-30. Owner: platform engineering.

## Why we log

Logs let us understand what a service did, investigate an incident and prove what happened. A log line is written for the person who will read it during an outage.

## Format

Every service writes structured JSON logs to its standard output. Each line carries a timestamp in UTC, the service name, the level and a message. Request identifiers are propagated so that one request can be followed across services.

## Levels

In production, the log level is WARNING. A service may raise its level temporarily during an investigation, with a ticket that says when it goes back.

## Collection

Application logs are shipped to the central Elasticsearch cluster. Services never write log files on local disks that nobody collects.

## What never goes in a log

Secrets, tokens and full card numbers are never logged. Personal data is logged only when the investigation needs it, and is masked otherwise.
