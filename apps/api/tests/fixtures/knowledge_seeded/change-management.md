# Change management process

Last reviewed: 2026-07-08. Owner: IT operations.

## Changes

Every change to a production system is recorded as a change request, with its plan, its rollback and its owner. Standard changes are pre-approved; normal changes are approved by the change board.

## Incidents caused by changes

A major incident is any incident that stops production for more than four hours. A change that caused a major incident is reviewed by the change board before it is attempted again.

## Development environments

In the development environment, the log level is DEBUG. For development and test services, alerts are acknowledged the next working day.

## Tools

Developers may install tools outside the approved catalogue on their sandbox machines, as recorded in exception EX-12. Sandbox machines never hold production data.

## Freeze periods

No normal change is made during the year-end freeze, from 20 December to 3 January, except an emergency change approved by the head of operations.
