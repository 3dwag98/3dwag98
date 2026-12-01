# Detection signals

Signals are **leads, not findings**. A unit becomes a candidate when two or
more distinct signal kinds meet in it, or when one signal comes with a
concrete reachable failure.

## Universal signals (any stack)

| Kind | What it looks like | Why it matters |
|---|---|---|
| `status_field` | `status`, `state`, `phase`, `stage`, `step`, `lifecycle`, `mode` property/column | the classic carrier |
| `status_write` | assignment/update to the above from >1 place, `setStatus`, `update(... status=...)`, `UPDATE x SET status` | scattered writers mean there is no owner |
| `status_branch` | `switch/match/when/case` on status, `if status ==` chains | there is a reader for each state, and gaps where one is missing |
| `bool_cluster` | `is_*`, `has_*`, `*_done`, `*ing` flags (`isLoading`, `isSyncing`, `processed`, `locked`) on one type | impossible combinations |
| `nullable_ts` | `*_at`, `*_on`, `*_time` columns (`paid_at`, `cancelled_at`, `deleted_at`, `expires_at`) | a lifecycle encoded by presence |
| `enum_def` | `enum ...Status/State/Phase`, `const STATUS_*`, string unions `'pending' \| 'done'` | the state set (often incomplete) |
| `retry_lease` | `retry`, `attempts`, `retry_count`, `backoff`, `lease`, `locked_until`, `heartbeat`, `visibility_timeout`, `claimed_by` | job/worker lifecycles with stuck states |
| `timer` | `setTimeout`, `schedule`, `@Scheduled`, `cron`, `celery beat`, `ticker`, `expires`, `ttl`, `sweeper`, `reaper` | time-driven transitions that nobody owns |
| `event_emit` | `publish`, `send`, `emit`, `produce`, `KafkaTemplate.send`, `outbox`, `domain event` | transitions that leave the process |
| `event_consume` | `@KafkaListener`, `@RabbitListener`, `@SqsListener`, `subscribe`, `consumer`, `on(…)`, `handler`, webhooks | transitions triggered from outside |
| `lock_guard` | `FOR UPDATE`, `version`/`@Version`, `optimistic`, `compare_and_set`, `WHERE status =`, `SETNX`, advisory locks | evidence *against* races: needed for verification |
| `workflow_engine` | Temporal, Camunda, BPMN, Step Functions, Airflow, Spring State Machine, Symfony Workflow, AASM, django-fsm, `transitions`, Stateless, XState, Squirrel, looplab/fsm, statesman, workflow-core | explicit machines (still map them, and look for writers that bypass them) |
| `cancel_reset` | `cancel`, `abort`, `reset`, `rollback`, `compensate`, `revert`, `undo`, `close`, `dispose`, `teardown` | incomplete resets and leaked work |
| `idempotency` | `idempotency_key`, `dedup`, `processed_events`, `message_id`, `exactly once`, `upsert` | evidence for or against duplicate transitions |
| `migration_state` | migrations that add/alter status columns, defaults, backfills, CHECK constraints, triggers | hidden writers and default-created states |

## Stack-specific patterns (ripgrep, case-insensitive where sensible)

### Java / Kotlin / Spring
```
rg -n "enum\s+\w*(Status|State|Phase|Stage|Step)\b" -g '*.{java,kt}'
rg -n "\bset(Status|State|Phase)\s*\(" -g '*.{java,kt}'
rg -n "@(Transactional|Scheduled|KafkaListener|RabbitListener|SqsListener|JmsListener|EventListener|TransactionalEventListener|Version|Retryable)" -g '*.{java,kt}'
rg -n "StateMachine(Factory|Builder|Config)|EnumStateMachineConfigurerAdapter|withExternal\(\)" -g '*.{java,kt}'
rg -n "@Query\(.*UPDATE.*(status|state)" -g '*.{java,kt}'
rg -n "PESSIMISTIC_WRITE|LockModeType|@Lock\(" -g '*.{java,kt}'
```
Also: Spring XML contexts, `@ConditionalOnProperty` (flags that change the wiring), Camunda `*.bpmn`, and JPA `@Enumerated`.

### C# / .NET
```
rg -n "enum\s+\w*(Status|State|Phase)\b" -g '*.cs'
rg -n "\.(Status|State)\s*=\s*" -g '*.cs'
rg -n "Stateless|StateMachine<|MassTransit.*StateMachine|Saga|IConsumer<|BackgroundService|IHostedService|Hangfire|Quartz" -g '*.cs'
rg -n "\[ConcurrencyCheck\]|RowVersion|\[Timestamp\]" -g '*.cs'
```

### TypeScript / JavaScript (backend and frontend)
```
rg -n "(status|state|phase|step)\s*[:=]\s*['\"]" -g '*.{ts,tsx,js,jsx,mjs,vue,svelte}'
rg -n "type\s+\w*(Status|State)\s*=\s*['\"]" -g '*.{ts,tsx}'
rg -n "\bis[A-Z]\w*(ing|ed)\b\s*[:=]|useState<boolean>|set(Is)?[A-Z]\w*(ing|Loading|Open)\(" -g '*.{ts,tsx,js,jsx}'
rg -n "createMachine|setup\(\{|useReducer|createSlice|xstate|zustand|redux" -g '*.{ts,tsx,js,jsx}'
rg -n "setTimeout|setInterval|AbortController|retry|backoff" -g '*.{ts,tsx,js,jsx}'
rg -n "bull|bullmq|agenda|kafkajs|amqplib|@aws-sdk/client-sqs|nats|\.subscribe\(" -g '*.{ts,js}'
```
Frontend-specific cases: stale async results (no request id / AbortController), parallel `isX` flags for mutually exclusive UI, wizard steps held in URL plus local state, and optimistic updates without rollback.

### Python (Django / FastAPI / Celery)
```
rg -n "class\s+\w*(Status|State|Phase)\w*\((str,\s*)?(Enum|TextChoices|IntegerChoices)" -g '*.py'
rg -n "(status|state)\s*=\s*models\.|FSMField|@transition|transitions\.Machine" -g '*.py'
rg -n "\.(status|state)\s*=\s*|update\((status|state)=|filter\(.*(status|state)" -g '*.py'
rg -n "@(shared_task|app\.task|celery\.task)|apply_async|countdown=|retry\(|beat_schedule|apscheduler" -g '*.py'
rg -n "select_for_update|F\(|update_or_create|get_or_create|IntegrityError" -g '*.py'
```

### Go
```
rg -n "type\s+\w*(Status|State|Phase)\s+(string|int)" -g '*.go'
rg -n "\.(Status|State)\s*=\s*|case\s+\w*(Status|State)\w*:" -g '*.go'
rg -n "time\.(After|NewTicker|NewTimer)|context\.WithTimeout|sync\.(Mutex|Once)|atomic\." -g '*.go'
rg -n "sarama|kafka-go|amqp|nats|sqs|temporal|cadence|looplab/fsm" -g '*.go'
```

### Ruby / Rails
```
rg -n "enum\s+:?(status|state)|aasm|state_machine|workflow\b|statesman" -g '*.rb'
rg -n "update(_column|_columns|_all)?\(.*(status|state)" -g '*.rb'
rg -n "perform_later|sidekiq_options|retry_on|discard_on|with_lock|lock!" -g '*.rb'
```

### SQL / migrations / DB
```
rg -n "(status|state|phase)\s+(varchar|text|enum|int|smallint)|CREATE TYPE .* AS ENUM|CHECK\s*\(.*(status|state)" -g '*.{sql,xml,yaml,yml}'
rg -n "UPDATE\s+\w+\s+SET\s+.*(status|state)" -g '*.sql'
rg -n "CREATE (OR REPLACE )?TRIGGER|DEFAULT\s+'(pending|new|draft|active)'" -g '*.sql'
```
Also: Liquibase/Flyway/Alembic/Rails/EF migrations, and backfill scripts that stamp a status in bulk (they create states that the application code never creates).

### Messaging, workflow and infra definitions
```
rg -n "topic|queue|exchange|routing[_-]?key|subject|stream" -g '*.{yaml,yml,json,properties,conf,tf}'
rg -l "asyncapi|\.avsc|\.proto" .
rg --files -g '*.bpmn' -g '*.asl.json' -g '*statemachine*' -g '*workflow*' -g '*dag*.py'
```
CronJobs in k8s/helm and `schedule:` blocks in CI or serverless configs are transition executors too.

## Signals that look like machines but usually are not
- Independent feature toggles and preference booleans.
- A lone `loading` flag handled by a framework (React Query, SWR, Apollo) with no custom coordination.
- DTO/view-model status fields that only mirror the source of truth. Map them as `projection` parts of the real machine instead.
- Logging/metrics "state" labels.

Record each dismissal with a one-line reason under `unreviewed_candidates` or
`dismissed`, so a re-run does not re-investigate it.
