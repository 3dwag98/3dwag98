# Distributed lifecycle checks (microservices and modular monoliths)

A lifecycle that crosses a process boundary is one machine with several
**parts**: an *owner* (source of truth), *projections* (mirrors in other
services, caches, search indexes, clients), and *executors* (consumers, jobs,
sagas, workflow engines). Model it as `kind: "distributed"` in the map.

## How to join local machines into a distributed one
Use these keys, strongest first:
1. The same event/topic/queue name appears in a producer and a consumer.
2. The same enum literal set (or a subset) appears in two services (proto/Avro/JSON schema, or copied enums).
3. A shared identifier (`order_id`, `paymentIntentId`) is written alongside a status in more than one store.
4. Synchronous calls (HTTP/gRPC client) that pass or return the status.
5. Docs/ADRs/runbooks naming the flow ("checkout saga", "provisioning pipeline").

## Checklist per distributed machine

| Check | What to look for | Typical defect |
|---|---|---|
| Ownership | Is exactly one service allowed to write the authoritative state? | two services write the same status column/table (shared DB) |
| Dual write | Is the DB commit and the event publish in one atomic unit (outbox/CDC/transactional producer)? | status saved, event lost (or the reverse) on a crash |
| Delivery semantics | At-least-once? Are consumers idempotent (processed-message table, conditional update, natural key upsert)? | double charge / double email on redelivery |
| Ordering | Partition key = aggregate id? Do consumers compare version/sequence/timestamp before applying? | a late `payment.pending` overwrites `payment.captured` |
| Enum drift | Does the consumer handle every producer state? What happens to an unknown value? | a new state silently ignored, or a consumer crash and DLQ |
| Schema evolution | Event versioning, optional fields, defaults | an old consumer maps a missing field to the wrong state |
| Timeouts | Who moves a record out of `pending/awaiting_*` if the other side never answers? Is there a sweeper/reaper with an owner? | records stuck forever; health checks still green |
| Compensation | For each forward saga step, is there a compensating step? Is it idempotent and ordered? | refund issued twice; inventory never released |
| DLQ / poison | Where do failed messages go? Who replays them, and is the replay safe in the current state? | DLQ grows forever; replay applies a stale transition |
| Webhooks / 3rd party | Retries from the provider, signature checks, out-of-order delivery, status mapping table | provider status not mapped, so the record stays stuck |
| Read-your-writes | Do clients or other services read a projection right after a write? | UI shows the old state and the user retries, causing a double action |
| Caches | Is a TTL cache of the status invalidated on transition? | authorisation decisions based on a stale state |
| Batch / cron writers | Nightly jobs, reconciliation, backfills, ops scripts writing status | they bypass guards and create impossible combinations |
| Cross-repo | Producers or consumers outside the analysed repos | mark the part `external: true`; label dependent findings Likely |

## Output for each distributed machine
- `parts[]`: local machine IDs, with role `owner|projection|executor|external`.
- A sequence diagram of the happy path, plus one for each Confirmed/Likely race.
- `contracts[]`: topics, endpoints and schemas, with producer and consumer `path:line`.
- Findings tagged with the check that produced them.
