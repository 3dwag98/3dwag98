#!/usr/bin/env python3
"""Deterministic scout for the system-context-map skill.  Standard library only, offline.

It harvests every fact that does not need a language model, so that model
reasoning is spent on interpretation only:

  units, modules, tech stack (with evidence), entrypoints (HTTP/gRPC/CLI/jobs/consumers),
  tables / ORM models, messaging topics (producers/consumers), tests (frameworks,
  fixtures, test->source map), config/env vars, feature flags, logs, metrics, spans,
  error classes/codes, external hosts, infra (Docker/compose/k8s/CI/terraform),
  canonical commands, a module dependency graph with file importance (PageRank),
  git churn / co-change, and state-machine signal hotspots.

Outputs (in --out):
  scout.json      everything above except the large streams
  signals.jsonl   state-machine signal hits {unit, file, line, kind, test, text}
  logs.jsonl      log statements {file, line, level, message}
  summary.txt     human-readable summary

Usage:
  python3 -I scout.py --root . --out docs/system-map/.work
  python3 -I scout.py --root ../orders --root ../payments --out docs/system-map/.work
  git diff --name-only <sha>..HEAD | python3 -I scout.py --root . --out ... --files-from -
Options: --only PREFIX (repeatable), --exclude PREFIX (repeatable), --max-file-kb 512,
         --git-days 365, --no-git, --config system-map.config.json
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

VERSION = "2.0.0"

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "vendor", "dist", "build", "out", "target",
    ".next", ".nuxt", ".venv", "venv", "env", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".gradle", ".idea", ".vscode", "coverage", ".terraform", "bin", "obj", "Pods",
    ".tox", "site-packages", ".cache", "tmp", "logs", ".dart_tool", "bower_components",
}
KEEP_HIDDEN = {".github", ".gitlab", ".circleci", ".buildkite"}
SOURCE_EXT = {
    ".java", ".kt", ".kts", ".scala", ".groovy", ".cs", ".fs", ".vb",
    ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte",
    ".py", ".go", ".rb", ".php", ".rs", ".ex", ".exs", ".erl", ".swift", ".m", ".dart",
    ".sql", ".xml", ".yaml", ".yml", ".json", ".properties", ".conf", ".tf", ".bpmn",
    ".proto", ".avsc", ".graphql", ".gql", ".toml", ".ini", ".cfg", ".gradle", ".cob", ".cbl", ".jcl",
}
CODE_EXT = SOURCE_EXT - {".xml", ".yaml", ".yml", ".json", ".properties", ".conf", ".tf", ".toml", ".ini", ".cfg", ".avsc", ".bpmn"}
LANG = {".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".scala": "Scala", ".groovy": "Groovy", ".cs": "C#",
        ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript",
        ".cjs": "JavaScript", ".vue": "Vue", ".svelte": "Svelte", ".py": "Python", ".go": "Go", ".rb": "Ruby",
        ".php": "PHP", ".rs": "Rust", ".ex": "Elixir", ".exs": "Elixir", ".swift": "Swift", ".dart": "Dart",
        ".sql": "SQL", ".proto": "Protobuf", ".cob": "COBOL", ".cbl": "COBOL", ".jcl": "JCL", ".fs": "F#"}
BUILD_FILES = {
    "pom.xml": "maven", "build.gradle": "gradle", "build.gradle.kts": "gradle", "settings.gradle": "gradle",
    "package.json": "node", "go.mod": "go", "pyproject.toml": "python", "setup.py": "python", "setup.cfg": "python",
    "requirements.txt": "python", "Pipfile": "python", "Gemfile": "ruby", "Cargo.toml": "rust",
    "composer.json": "php", "mix.exs": "elixir", "Chart.yaml": "helm", "Dockerfile": "docker",
    "serverless.yml": "serverless", "template.yaml": "sam", "pubspec.yaml": "dart",
}
LOCK_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "go.sum", "Cargo.lock", "Gemfile.lock", "composer.lock"}
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec|specs|it|e2e|integration[-_]?tests?|testing)(/|$)|(_test|\.test|\.spec|_spec|Test|Tests|IT|Spec)\.\w+$|(^|/)test_[^/]+\.py$|(^|/)conftest\.py$")

I = re.IGNORECASE

# ---------------------------------------------------------------- state-machine signals
SIGNALS: list[tuple[str, re.Pattern]] = [
    ("enum_def", re.compile(
        r"\benum\s+(class\s+)?\w*(Status|State|Phase|Stage|Step|Lifecycle)\b"
        r"|class\s+\w*(Status|State|Phase|Stage)\w*\s*\((str,\s*)?(Enum|StrEnum|IntEnum|TextChoices|IntegerChoices)"
        r"|type\s+\w*(Status|State|Phase|Stage)\s*=\s*['\"]"
        r"|type\s+\w*(Status|State|Phase)\s+(string|int)\b"
        r"|\b(const|final)\s+\w*\s*(STATUS|STATE)_[A-Z_]+\s*=")),
    ("status_field", re.compile(
        r"\b(status|state|phase|stage|lifecycle_state|workflow_state)\s*[:=]\s*(models\.|Column|mapped_column|Field|\w*(Status|State)\b|['\"]?\w+['\"]?\s*$)"
        r"|\b(status|state|phase)\s+(varchar|text|enum|int|smallint|character varying)", I)),
    ("status_write", re.compile(
        r"\.(status|state|phase|stage)\s*=(?!=)"
        r"|\bset_?(Status|State|Phase|Stage)\s*\("
        r"|\b(update|update_all|update_column|update_columns|filter\(.*\)\.update)\s*\(.*\b(status|state)\b"
        r"|\bUPDATE\s+\w+\s+SET\b.*\b(status|state|phase)\b"
        r"|\b(transition_?to|change_?status|mark_?as_?\w+|moveTo|advance)\s*\(", I)),
    ("status_branch", re.compile(
        r"\b(switch|match|when)\s*\(?.*\b(status|state|phase)\b"
        r"|\bcase\s+\w*(Status|State)\w*[.:]"
        r"|\b(status|state|phase)\s*(===?|!==?|==|!=|\bin\b|\bis\b)\s*['\"A-Z]", I)),
    ("bool_cluster", re.compile(
        r"\b(is|has|was|did|should)_?[A-Za-z]*(ing|ed|Done|Complete|Ready|Active|Open|Locked|Pending|Sent|Processed|Paid|Cancel\w*)\b\s*[:=]"
        r"|\b(processed|completed|cancelled|canceled|locked|archived|deleted|sent|paid|verified|confirmed)\s*[:=]\s*(true|false|True|False|Boolean|bool|models\.BooleanField)"
        r"|useState<boolean>|\bset(Is)?[A-Z]\w*(Loading|ing|Open)\(")),
    ("nullable_ts", re.compile(
        r"\b\w+_(at|on)\b\s*(:|=|\s)(\s*(Optional|datetime|timestamp|TIMESTAMP|DateTime|models\.DateTimeField|Column\(DateTime|Instant|LocalDateTime|time\.Time|Date))"
        r"|\b(paid|cancell?ed|deleted|archived|expires?|completed|shipped|refunded|failed|started|finished|locked|claimed|published|verified|confirmed)_?(At|_at|On|_on)\b", I)),
    ("retry_lease", re.compile(
        r"\b(retry_count|retries|attempts?|max_attempts|max_retries|backoff|retry_after|next_retry|lease|locked_until|lock_expires|heartbeat|claimed_by|visibility_timeout|dead_letter|dlq)\b"
        r"|@Retryable|retry_on|\.retry\(|sidekiq_options.*retry", I)),
    ("timer", re.compile(
        r"\bset(Timeout|Interval)\s*\(|@Scheduled|\bcron\b|beat_schedule|apscheduler|time\.(After|NewTicker|NewTimer)"
        r"|\b(sweeper|reaper|expire[rs]?|ttl|schedule[dr]?|countdown|eta)\b\s*[:=(]|CronJob|ScheduledExecutorService|Hangfire|Quartz|BackgroundService", I)),
    ("event_emit", re.compile(
        r"\b(publish|produce|emit|dispatch|send_message|sendMessage|send_task|apply_async|delay)\s*\("
        r"|KafkaTemplate|RabbitTemplate|\.send\s*\(\s*['\"]?[\w.\-]+['\"]?|outbox|DomainEvent|ApplicationEventPublisher|EventBridge|sns\.publish|PutEvents", I)),
    ("event_consume", re.compile(
        r"@(KafkaListener|RabbitListener|SqsListener|JmsListener|EventListener|TransactionalEventListener|StreamListener|Subscribe)"
        r"|IConsumer<|\b(subscribe|consume|on_message|onMessage|handle_event|handleEvent|webhook)\b\s*\(|@(shared_task|app\.task|celery\.task)"
        r"|\bconsumer\b\s*[:=]|perform_later|def perform\b", I)),
    ("lock_guard", re.compile(
        r"FOR\s+UPDATE|select_for_update|PESSIMISTIC_WRITE|LockModeType|@Lock\(|@Version\b|\bversion\s*[:=]|RowVersion|ConcurrencyCheck"
        r"|compare_?and_?(set|swap)|\bCAS\b|SETNX|\bSET\b.*\bNX\b|pg_advisory|with_lock|lock!|WHERE\s+.*\b(status|state)\s*=|\.filter\(.*(status|state).*\)\.update", I)),
    ("idempotency", re.compile(
        r"idempoten|dedup|de_dup|processed_(events|messages)|message_id|event_id|exactly.?once|upsert|ON\s+CONFLICT|get_or_create|update_or_create|INSERT\s+IGNORE", I)),
    ("cancel_reset", re.compile(
        r"\b(cancel|abort|reset|rollback|compensat\w*|revert|undo|teardown|dispose|cleanup|close)\w*\s*\(", I)),
    ("workflow_engine", re.compile(
        r"StateMachine(Factory|Builder|Config|<)|EnumStateMachineConfigurerAdapter|withExternal\(\)|@WithStateMachine"
        r"|\bStateless\b|MassTransitStateMachine|\baasm\b|\bstate_machine\b|statesman|\bFSMField\b|@transition\b|transitions\.Machine|\bMachine\(model"
        r"|createMachine|\bxstate\b|looplab/fsm|temporal|@WorkflowMethod|workflow\.ExecuteActivity|camunda|zeebe|bpmn|StepFunctions|\"StartAt\"\s*:|airflow|DAG\(", I)),
    ("migration_state", re.compile(
        r"(ADD|ALTER)\s+COLUMN\s+\w*(status|state|phase)\w*|CREATE\s+TYPE\s+\w+\s+AS\s+ENUM|CHECK\s*\(.*(status|state)"
        r"|DEFAULT\s+'(pending|new|draft|active|created|queued|open|initial)'|CREATE\s+(OR\s+REPLACE\s+)?TRIGGER"
        r"|add_column.*:(status|state)|op\.add_column\(.*(status|state)|AddColumn<.*(Status|State)", I)),
]

# ---------------------------------------------------------------- structural extractors
ROUTES = [
    ("spring", re.compile(r"@(Get|Post|Put|Delete|Patch|Request)Mapping\s*\(\s*(?:value\s*=\s*|path\s*=\s*)?\{?\s*\"([^\"]*)\"")),
    ("jaxrs", re.compile(r"@Path\s*\(\s*\"([^\"]+)\"")),
    ("express", re.compile(r"\b(app|router|server|fastify|api|routes?)\.(get|post|put|delete|patch|all)\s*\(\s*['\"`]([^'\"`]+)")),
    ("nest", re.compile(r"@(Get|Post|Put|Delete|Patch)\s*\(\s*['\"]([^'\"]*)['\"]")),
    ("pyweb", re.compile(r"@\w+(?:\.\w+)*\.(get|post|put|delete|patch|route|websocket|api_route)\s*\(\s*['\"]([^'\"]+)")),
    ("django", re.compile(r"\b(?:re_)?path\s*\(\s*r?['\"]([^'\"]*)['\"]\s*,\s*([\w.]+)")),
    ("go", re.compile(r"\.(GET|POST|PUT|DELETE|PATCH|HandleFunc|Handle|Get|Post|Put|Delete)\s*\(\s*\"(/[^\"]*)\"")),
    ("aspnet", re.compile(r"\[(?:Http(Get|Post|Put|Delete|Patch)|Route)\s*\(\s*\"([^\"]*)\"")),
    ("rails", re.compile(r"^\s*(get|post|put|patch|delete|resources?)\s+['\":]([\w/:{}\-]+)")),
]
GRPC_RPC = re.compile(r"^\s*rpc\s+(\w+)\s*\(\s*(\w+)\s*\)\s*returns\s*\(\s*(\w+)")
GRAPHQL_OP = re.compile(r"^\s*type\s+(Query|Mutation|Subscription)\b")
CLI = [
    re.compile(r"add_parser\(\s*['\"]([\w\-]+)"), re.compile(r"@\w+\.command\(\s*(?:['\"]([\w\-]+)['\"])?"),
    re.compile(r"Use:\s*\"([\w\-]+)"), re.compile(r"class\s+(\w+)\(BaseCommand\)"),
]
JOB = re.compile(r"@Scheduled\s*\(([^)]*)\)|beat_schedule|crontab\(([^)]*)\)|schedule\.every|@periodic_task|cron\s*[:=]\s*['\"]([^'\"]+)|CronJob|RecurringJob\.AddOrUpdate|\.cron\(\s*['\"]([^'\"]+)", I)
TABLES = [
    re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"\[]?(?:\w+[`\"\]]?\.)?[`\"\[]?(\w+)", I),
    re.compile(r"__tablename__\s*=\s*['\"](\w+)"), re.compile(r"@Table\s*\(\s*name\s*=\s*\"(\w+)\""),
    re.compile(r"create_table\s*[:(]\s*:?['\"]?(\w+)"), re.compile(r"op\.create_table\(\s*['\"](\w+)"),
    re.compile(r"class\s+(\w+)\s*\(\s*(?:models\.Model|db\.Model|SQLModel\s*,\s*table\s*=\s*True|ApplicationRecord|ActiveRecord::Base)"),
    re.compile(r"\bmodel\s*\(\s*['\"](\w+)['\"]\s*,"), re.compile(r"^model\s+(\w+)\s*\{"),
    re.compile(r"DbSet<(\w+)>"), re.compile(r"@Entity\s*\(\s*['\"](\w+)['\"]"),
]
MSG_NAME = re.compile(
    r"""(?:topic|topics|queue|queues|exchange|routing_?key|subject|stream|channel|event_?type|eventName|event_name)\s*[:=]\s*['"]([\w.\-:/]{3,80})['"]"""
    r"""|@(?:KafkaListener|RabbitListener|SqsListener|JmsListener)\s*\(\s*(?:topics?\s*=\s*|queues?\s*=\s*|destination\s*=\s*)?\{?\s*['"]([\w.\-:/]{3,80})['"]"""
    r"""|\.(?:send|publish|produce|emit|subscribe)\s*\(\s*['"]([\w.\-:/]{3,80})['"]""", I)
PRODUCER_HINT = re.compile(r"send|publish|produce|emit|Template|outbox|dispatch", I)
CONSUMER_HINT = re.compile(r"Listener|subscribe|consume|on_message|onMessage|handle|webhook|queues?\s*=|topics?\s*=", I)
ENV = re.compile(r"os\.environ(?:\.get)?\s*[\[(]\s*['\"](\w+)|os\.getenv\(\s*['\"](\w+)|process\.env\.(\w+)|process\.env\[\s*['\"](\w+)"
                 r"|System\.getenv\(\s*\"(\w+)|@Value\(\s*\"\$\{([\w.\-]+)|os\.Getenv\(\s*\"(\w+)|ENV\[\s*['\"](\w+)|ENV\.fetch\(\s*['\"](\w+)"
                 r"|GetEnvironmentVariable\(\s*\"(\w+)|env\(\s*['\"]([A-Z][A-Z0-9_]+)['\"]")
FLAG = re.compile(r"\b(?:isEnabled|is_enabled|variation|boolVariation|bool_variation|isFeatureEnabled|feature_enabled|flag_enabled|is_active|isOn|getFeatureValue|enabled\?)\s*\(\s*[:'\"]([\w.\-:]{3,80})", I)
LOG = re.compile(r"\b(?:log|logger|LOG|LOGGER|_log|_logger|self\.log|self\.logger|logging|console|Log|slog|zap\.L\(\)|log\.WithFields\([^)]*\))\.(debug|info|warn|warning|error|exception|critical|fatal|Debug|Info|Warn|Error|Fatal|Information|Warning|Critical)\w*\(\s*(?:f|r)?['\"`]([^'\"`]{3,200})")
METRIC = re.compile(r"\b(?:Counter|Gauge|Histogram|Summary|UpDownCounter)\s*\(\s*['\"]([\w.:\-]{3,100})|meter\.(?:create_)?(?:counter|histogram|gauge|up_down_counter)\w*\(\s*['\"]([\w.\-]+)"
                    r"|statsd\.\w+\(\s*['\"]([\w.\-]+)|Metrics\.(?:counter|timer|gauge|summary)\(\s*\"([\w.\-]+)|registry\.(?:counter|timer|gauge)\(\s*\"([\w.\-]+)"
                    r"|(?:increment|histogram|gauge|timing|distribution)\(\s*['\"]([a-z][\w.\-]{3,100})['\"]", I)
SPAN = re.compile(r"start_as_current_span\(\s*['\"]([^'\"]+)|start_span\(\s*['\"]([^'\"]+)|startSpan\(\s*['\"`]([^'\"`]+)|startActiveSpan\(\s*['\"`]([^'\"`]+)|tracer\.Start\(\s*\w+\s*,\s*\"([^\"]+)|@WithSpan\(\s*\"?([^\")]*)|@Traced")
ERR_CLASS = re.compile(r"\bclass\s+(\w+(?:Error|Exception|Fault))\b")
ERR_CODE = re.compile(r"\b((?:ERR|E|ERROR)_[A-Z0-9_]{3,})\s*[:=]|\b(?:error_?code|errorCode|code)\s*[:=]\s*['\"]([A-Z][A-Z0-9_\-.]{3,})['\"]")
HOST = re.compile(r"https?://([a-zA-Z0-9][\w\-.]*\.[a-zA-Z]{2,})(?::\d+)?")
HOST_IGNORE = re.compile(r"(^|\.)(localhost|example\.(com|org|net)|w3\.org|json-schema\.org|schemas\.\w+|xmlns\.\w+|apache\.org|github\.com|githubusercontent\.com|python\.org|mozilla\.org|npmjs\.(com|org)|pypi\.org|maven\.org|springframework\.org|readthedocs\.io|stackoverflow\.com|wikipedia\.org|opensource\.org|creativecommons\.org|swagger\.io|openapis\.org|googleapis\.com/auth|fonts\.googleapis\.com|cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com)$")
FIXTURE = re.compile(r"@pytest\.fixture|class\s+(\w+Factory)\s*\(|FactoryBot\.define|^\s*factory\s+:(\w+)|def\s+(make_\w+|create_\w+|build_\w+)\s*\(|@BeforeEach|@BeforeAll|beforeEach\s*\(|beforeAll\s*\(|Testcontainers|@Testcontainers|GenericContainer|\bfixtures?\s*[:=]|func\s+(new\w+Fixture|setup\w*)\s*\(", I)
FRAMEWORK_HINT = [
    ("pytest", re.compile(r"\bimport pytest|@pytest\.|conftest")), ("unittest", re.compile(r"unittest\.TestCase")),
    ("jest", re.compile(r"\bfrom ['\"]@jest|jest\.(fn|mock)|\bdescribe\(.*\bit\(", I)), ("vitest", re.compile(r"from ['\"]vitest")),
    ("mocha", re.compile(r"from ['\"]mocha|require\(['\"]mocha")), ("junit5", re.compile(r"org\.junit\.jupiter")), ("junit4", re.compile(r"org\.junit\.Test\b")),
    ("testng", re.compile(r"org\.testng")), ("go-test", re.compile(r"\*testing\.T\b")), ("rspec", re.compile(r"RSpec\.describe|^describe\s")),
    ("xunit", re.compile(r"\[Fact\]|\[Theory\]")), ("nunit", re.compile(r"\[Test\]|\[TestFixture\]")), ("playwright", re.compile(r"@playwright/test")),
    ("cypress", re.compile(r"\bcy\.(visit|get)\(")), ("testcontainers", re.compile(r"testcontainers", I)), ("hypothesis", re.compile(r"from hypothesis")),
    ("pact", re.compile(r"pact", I)),
]
STACK_CATALOG = {
    "web": ["express", "fastify", "@nestjs/core", "koa", "next", "nuxt", "react", "vue", "@angular/core", "svelte", "django", "flask", "fastapi",
            "starlette", "aiohttp", "tornado", "spring-boot-starter-web", "spring-boot-starter-webflux", "quarkus", "micronaut", "gin-gonic/gin",
            "labstack/echo", "gofiber/fiber", "go-chi/chi", "gorilla/mux", "rails", "sinatra", "Microsoft.AspNetCore", "laravel", "phoenix", "grpc", "graphql", "apollo"],
    "data": ["sqlalchemy", "alembic", "psycopg", "asyncpg", "pymongo", "motor", "prisma", "typeorm", "sequelize", "mongoose", "knex", "drizzle-orm",
             "hibernate", "spring-boot-starter-data-jpa", "spring-data", "mybatis", "jooq", "flyway", "liquibase", "gorm", "sqlx", "pgx", "activerecord",
             "EntityFrameworkCore", "Dapper", "redis", "ioredis", "lettuce", "jedis", "elasticsearch", "opensearch", "cassandra", "dynamodb", "mysql", "pg", "sqlite"],
    "messaging": ["kafka", "kafkajs", "confluent", "sarama", "segmentio/kafka-go", "spring-kafka", "amqp", "amqplib", "pika", "aio-pika", "kombu", "celery",
                  "bull", "bullmq", "sidekiq", "resque", "rabbitmq", "spring-boot-starter-amqp", "nats", "sqs", "sns", "pubsub", "MassTransit", "NServiceBus", "eventbridge", "rq", "dramatiq"],
    "workflow": ["temporal", "camunda", "zeebe", "xstate", "aasm", "statesman", "django-fsm", "transitions", "Stateless", "spring-statemachine",
                 "apache-airflow", "prefect", "dagster", "looplab/fsm", "step-functions", "conductor"],
    "testing": ["pytest", "jest", "vitest", "mocha", "chai", "junit", "testng", "mockito", "assertj", "testcontainers", "rspec", "factory_bot",
                "factory-boy", "faker", "cypress", "playwright", "xunit", "nunit", "moq", "gomock", "testify", "hypothesis", "pact", "wiremock", "supertest", "msw"],
    "observability": ["opentelemetry", "prometheus", "micrometer", "datadog", "dd-trace", "ddtrace", "newrelic", "sentry", "structlog", "winston", "pino",
                      "bunyan", "logback", "log4j", "slf4j", "serilog", "zap", "logrus", "zerolog", "honeycomb", "elastic-apm", "statsd"],
    "feature_flags": ["launchdarkly", "unleash", "flipper", "flagsmith", "growthbook", "split", "openfeature", "configcat"],
    "auth": ["passport", "jsonwebtoken", "pyjwt", "jose", "oauth", "keycloak", "auth0", "spring-boot-starter-security", "devise", "okta", "cognito", "IdentityServer"],
    "http_client": ["axios", "node-fetch", "got", "requests", "httpx", "aiohttp", "okhttp", "feign", "retrofit", "resty", "RestSharp", "faraday", "webclient"],
    "integrations": ["stripe", "braintree", "adyen", "paypal", "twilio", "sendgrid", "mailgun", "postmark", "slack", "boto3", "aws-sdk", "@aws-sdk",
                     "google-cloud", "azure", "firebase", "salesforce", "hubspot", "segment", "shopify", "plaid", "dynatrace"],
}
WORKFLOW_FILES = re.compile(r"\.bpmn$|\.asl\.json$|statemachine|state-machine|workflow\.(ya?ml|json)$|(^|/)dags?/", I)

# ---------------------------------------------------------------- import extraction
PY_IMPORT = re.compile(r"^\s*(?:from\s+(\.*[\w.]*)\s+import\s+([\w*, ()]+)|import\s+([\w.]+))")
JS_IMPORT = re.compile(r"""(?:import\s[^'"]*?from\s*|import\s*\(\s*|require\s*\(\s*|export\s[^'"]*?from\s*)['"]([^'"]+)['"]""")
JAVA_IMPORT = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+)\s*;")
JAVA_PKG = re.compile(r"^\s*package\s+([\w.]+)")
GO_IMPORT_LINE = re.compile(r"^\s*(?:import\s+)?(?:\w+\s+)?\"([\w.\-/]+)\"")
CS_USING = re.compile(r"^\s*using\s+(?:static\s+)?([\w.]+)\s*;")
CS_NS = re.compile(r"^\s*namespace\s+([\w.]+)")
RB_REQ = re.compile(r"^\s*require_relative\s+['\"]([^'\"]+)")
STRIP_SEGMENTS = {"src", "main", "java", "kotlin", "scala", "app", "lib", "internal", "pkg", "cmd", "source", "sources", "python", "js", "ts", "server", "backend"}
TLD = {"com", "org", "net", "io", "de", "uk", "co", "fr", "nl", "dev", "ai", "in"}


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def git(root: Path, *args: str, timeout: int = 120) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


class Scout:
    def __init__(self, args):
        self.args = args
        self.roots = [Path(r).resolve() for r in args.root]
        self.multi = len(self.roots) > 1
        self.units: list[dict] = []
        self.files: list[dict] = []               # {disp, abs, root, rel, unit, module, ext, test, lines}
        self.by_disp: dict[str, dict] = {}
        self.signal_kinds_file: dict[str, Counter] = defaultdict(Counter)
        self.signal_kinds_unit: dict[str, Counter] = defaultdict(Counter)
        self.msg: dict[str, dict] = defaultdict(lambda: {"producers": set(), "consumers": set(), "mentions": set()})
        self.entrypoints: list[dict] = []
        self.tables: dict[str, dict] = {}
        self.env: dict[str, set] = defaultdict(set)
        self.flags: dict[str, set] = defaultdict(set)
        self.metrics: dict[str, set] = defaultdict(set)
        self.spans: dict[str, set] = defaultdict(set)
        self.err_classes: dict[str, str] = {}
        self.err_codes: dict[str, set] = defaultdict(set)
        self.hosts: dict[str, set] = defaultdict(set)
        self.fixtures: list[dict] = []
        self.test_frameworks: dict[str, set] = defaultdict(set)
        self.workflow_files: list[str] = []
        self.infra = {"docker": [], "compose_services": [], "k8s": [], "ci": [], "terraform": [], "serverless": []}
        self.stack: dict[tuple, dict] = {}
        self.commands: list[dict] = []
        self.imports: dict[str, set] = defaultdict(set)  # disp -> set(disp)
        self.raw_imports: list[tuple] = []                # (disp, lang, spec, extra)
        self.n_signals = 0
        self.n_logs = 0

    # ------------------------------------------------------------ helpers
    def disp(self, root: Path, rel: str) -> str:
        return f"{root.name}//{rel}" if self.multi else rel

    def walk(self, root: Path):
        for dirpath, dirnames, filenames in os.walk(root):
            rel_dir = os.path.relpath(dirpath, root)
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and (not d.startswith(".") or d in KEEP_HIDDEN)
                           and not any((os.path.join(rel_dir, d) if rel_dir != "." else d).startswith(e) for e in self.args.exclude)]
            yield dirpath, dirnames, filenames

    def detect_units(self):
        units: dict[str, dict] = {}
        for root in self.roots:
            for dirpath, _, filenames in self.walk(root):
                markers = sorted({BUILD_FILES[f] for f in filenames if f in BUILD_FILES}
                                 | {"dotnet" for f in filenames if f.endswith((".csproj", ".sln", ".fsproj"))})
                if not markers or markers == ["docker"] and dirpath != str(root):
                    if not markers:
                        continue
                p = Path(dirpath)
                rel = str(p.relative_to(root))
                uid = (f"{root.name}/{rel}" if rel != "." else root.name) if self.multi else (rel if rel != "." else root.name)
                units[uid] = {"id": uid, "path": str(p), "rel": rel, "repo": root.name, "build": markers,
                              "files": 0, "code_files": 0, "loc": 0, "test_files": 0, "langs": Counter(), "manifests": [f for f in filenames if f in BUILD_FILES or f.endswith(".csproj")]}
        for root in self.roots:
            if not any(u["repo"] == root.name for u in units.values()):
                units[root.name] = {"id": root.name, "path": str(root), "rel": ".", "repo": root.name, "build": [], "files": 0,
                                    "code_files": 0, "loc": 0, "test_files": 0, "langs": Counter(), "manifests": []}
        self.units = sorted(units.values(), key=lambda u: -len(u["path"]))  # deepest first for matching

    def unit_for(self, abs_path: str) -> dict:
        for u in self.units:
            up = u["path"].rstrip("/") + "/"
            if abs_path.startswith(up) or abs_path == u["path"]:
                return u
        return self.units[-1]

    @staticmethod
    def module_for(rel_in_unit: str) -> str:
        parts = [p for p in rel_in_unit.split("/")[:-1]]
        i = 0
        while i < len(parts) and parts[i].lower() in STRIP_SEGMENTS:
            i += 1
        if i < len(parts) and parts[i] in TLD and i + 1 < len(parts):
            i += 2
        rest = parts[i:]
        return rest[0] if rest else "(root)"

    # ------------------------------------------------------------ main scan
    def scan(self):
        files_from = None
        if self.args.files_from:
            src = sys.stdin if self.args.files_from == "-" else open(self.args.files_from, encoding="utf-8")
            files_from = {l.strip() for l in src if l.strip()}
        self.detect_units()
        max_bytes = self.args.max_file_kb * 1024
        sig_out = open(self.out / "signals.jsonl", "w", encoding="utf-8")
        log_out = open(self.out / "logs.jsonl", "w", encoding="utf-8")
        for root in self.roots:
            for dirpath, _, filenames in self.walk(root):
                for f in filenames:
                    p = Path(dirpath) / f
                    rel = str(p.relative_to(root)).replace(os.sep, "/")
                    if f in LOCK_FILES:
                        continue
                    ext = p.suffix.lower()
                    special = f in ("Dockerfile", "Makefile", "Jenkinsfile", "Procfile") or f.startswith("Dockerfile")
                    if ext not in SOURCE_EXT and not special:
                        continue
                    if self.args.only and not any(rel.startswith(o) for o in self.args.only):
                        continue
                    if files_from is not None and rel not in files_from and str(p) not in files_from:
                        continue
                    try:
                        if p.stat().st_size > max_bytes:
                            continue
                        text = p.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    self.scan_file(root, p, rel, ext, f, text, sig_out, log_out)
        sig_out.close()
        log_out.close()

    def scan_file(self, root, p, rel, ext, fname, text, sig_out, log_out):
        u = self.unit_for(str(p))
        disp = self.disp(root, rel)
        rel_in_unit = os.path.relpath(str(p), u["path"]).replace(os.sep, "/")
        is_test = bool(TEST_PATH.search(rel))
        lines = text.splitlines()
        rec = {"disp": disp, "abs": str(p), "root": root, "rel": rel, "unit": u["id"], "ext": ext, "test": is_test,
               "lines": len(lines), "module": f"{u['id']}::{self.module_for(rel_in_unit)}"}
        self.files.append(rec)
        self.by_disp[disp] = rec
        u["files"] += 1
        if ext in CODE_EXT:
            u["code_files"] += 1
            u["loc"] += len(lines)
            if ext in LANG:
                u["langs"][LANG[ext]] += len(lines)
        if is_test:
            u["test_files"] += 1
            for name, rx in FRAMEWORK_HINT:
                if rx.search(text):
                    self.test_frameworks[name].add(u["id"])
        if WORKFLOW_FILES.search(rel):
            self.workflow_files.append(disp)
        self.infra_file(disp, rel, fname, ext, text)
        if fname in BUILD_FILES or fname.endswith(".csproj") or fname in ("Makefile",):
            self.manifest(u, disp, fname, text)
        go_block = False
        in_doc = False
        for ln, line in enumerate(lines, 1):
            if len(line) > 2000:
                continue
            if ext == ".py":
                q = line.count('"""') + line.count("'''")
                was_doc = in_doc
                if q % 2 == 1:
                    in_doc = not in_doc
                if was_doc or (q and in_doc) or (q >= 2 and line.strip()[:3] in ('"""', "'''")):
                    continue
            loc = f"{disp}:{ln}"
            # state-machine signals
            if ext in SOURCE_EXT:
                for kind, rx in SIGNALS:
                    if rx.search(line):
                        self.n_signals += 1
                        if not is_test:
                            self.signal_kinds_file[disp][kind] += 1
                            self.signal_kinds_unit[u["id"]][kind] += 1
                        sig_out.write(json.dumps({"unit": u["id"], "file": disp, "line": ln, "kind": kind, "test": is_test,
                                                  "text": line.strip()[:160]}) + "\n")
            # messaging
            for m in MSG_NAME.finditer(line):
                name = next(g for g in m.groups() if g)
                e = self.msg[name]
                (e["consumers"] if CONSUMER_HINT.search(line) else e["producers"] if PRODUCER_HINT.search(line) else e["mentions"]).add(loc)
            if is_test:
                if FIXTURE.search(line):
                    nxt = lines[ln] if ln < len(lines) else ""
                    name = re.search(r"(?:def|class|func|factory)\s+:?(\w+)", line + " " + nxt)
                    self.fixtures.append({"name": name.group(1) if name else line.strip()[:60], "loc": loc, "unit": u["id"]})
                self.imports_line(disp, ext, line, go_block)
                if ext == ".go":
                    go_block = self.go_block_state(line, go_block)
                continue
            if ext not in CODE_EXT and ext not in (".yaml", ".yml", ".properties", ".conf", ".toml", ".json", ".xml", ".ini", ".cfg"):
                continue
            self.entry_line(u, disp, rel, ext, line, ln, lines)
            for rx in TABLES:
                m = rx.search(line)
                if m and ext in CODE_EXT | {".xml", ".yaml", ".yml"}:
                    t = m.group(1)
                    if t and t.lower() not in ("if", "table", "the", "base", "model") and len(t) > 1:
                        self.tables.setdefault(t, {"name": t, "locs": [], "units": set()})
                        self.tables[t]["locs"].append(loc)
                        self.tables[t]["units"].add(u["id"])
            for m in ENV.finditer(line):
                self.env[next(g for g in m.groups() if g)].add(loc)
            for m in FLAG.finditer(line):
                self.flags[m.group(1)].add(loc)
            for m in HOST.finditer(line):
                h = m.group(1).lower().rstrip(".")
                if not HOST_IGNORE.search(h):
                    self.hosts[h].add(loc)
            if ext in CODE_EXT:
                m = LOG.search(line)
                if m:
                    self.n_logs += 1
                    log_out.write(json.dumps({"file": disp, "line": ln, "unit": u["id"], "level": m.group(1).lower(), "message": m.group(2)}) + "\n")
                for m in METRIC.finditer(line):
                    self.metrics[next(g for g in m.groups() if g)].add(loc)
                m = SPAN.search(line)
                if m:
                    self.spans[next((g for g in m.groups() if g), "@Traced")].add(loc)
                m = ERR_CLASS.search(line)
                if m:
                    self.err_classes.setdefault(m.group(1), loc)
                for m in ERR_CODE.finditer(line):
                    self.err_codes[next(g for g in m.groups() if g)].add(loc)
                self.imports_line(disp, ext, line, go_block)
                if ext == ".go":
                    go_block = self.go_block_state(line, go_block)

    @staticmethod
    def go_block_state(line: str, in_block: bool) -> bool:
        s = line.strip()
        if s.startswith("import ("):
            return True
        if in_block and s.startswith(")"):
            return False
        return in_block

    COMMENT = re.compile(r"^\s*(#|//|\*|/\*|--|\"\"\"|\'\'\'|<!--)")

    def entry_line(self, u, disp, rel, ext, line, ln, lines):
        loc = f"{disp}:{ln}"
        if self.COMMENT.match(line):
            return
        for fw, rx in ROUTES:
            if fw == "rails" and not rel.endswith("routes.rb"):
                continue
            if fw == "django" and not re.search(r"urls?\.py$", rel):
                continue
            if fw in ("express", "go") and ext not in (".js", ".ts", ".mjs", ".cjs", ".go", ".tsx", ".jsx"):
                continue
            m = rx.search(line)
            if not m:
                continue
            g = m.groups()
            if fw in ("spring", "nest", "aspnet"):
                method, path = (g[0] or "ANY").upper().replace("REQUEST", "ANY"), g[-1]
            elif fw == "jaxrs":
                method, path = "ANY", g[0]
            elif fw in ("express", "pyweb", "go"):
                method, path = g[-2].upper(), g[-1]
                if fw == "pyweb" and method in ("ROUTE", "API_ROUTE"):
                    mm = re.search(r"methods\s*=\s*\[([^\]]+)\]", line)
                    method = ",".join(x.strip(" '\"").upper() for x in mm.group(1).split(",")) if mm else "ANY"
                if method in ("HANDLEFUNC", "HANDLE"):
                    method = "ANY"
            elif fw == "django":
                method, path = "ANY", "/" + g[0].lstrip("^").rstrip("$")
            else:
                method, path = g[0].upper(), g[1]
            if fw == "express" and not path.startswith("/"):
                continue
            handler = self.next_def(lines, ln)
            self.entrypoints.append({"unit": u["id"], "type": "http", "framework": fw, "method": method, "name": path,
                                     "loc": loc, "handler": handler})
            return
        if ext == ".proto":
            m = GRPC_RPC.search(line)
            if m:
                self.entrypoints.append({"unit": u["id"], "type": "grpc", "method": "RPC", "name": m.group(1),
                                         "loc": loc, "handler": f"{m.group(2)} -> {m.group(3)}"})
            return
        if ext in (".graphql", ".gql") and GRAPHQL_OP.search(line):
            self.entrypoints.append({"unit": u["id"], "type": "graphql", "method": GRAPHQL_OP.search(line).group(1).upper(), "name": "schema", "loc": loc})
            return
        m = JOB.search(line)
        if m and ext in CODE_EXT:
            sched = next((g for g in m.groups() if g), line.strip()[:80])
            self.entrypoints.append({"unit": u["id"], "type": "job", "method": "SCHEDULE", "name": sched.strip()[:80],
                                     "loc": loc, "handler": self.next_def(lines, ln)})
            return
        if re.search(r"@(KafkaListener|RabbitListener|SqsListener|JmsListener|StreamListener)|@(shared_task|app\.task|celery\.task)|IConsumer<|\.subscribe\(|basic_consume|\.consume\(", line):
            self.entrypoints.append({"unit": u["id"], "type": "consumer", "method": "CONSUME", "name": line.strip()[:100],
                                     "loc": loc, "handler": self.next_def(lines, ln)})
            return
        for rx in CLI:
            m = rx.search(line)
            if m and ext in CODE_EXT:
                self.entrypoints.append({"unit": u["id"], "type": "cli", "method": "CLI", "name": (m.group(1) or self.next_def(lines, ln) or "command"),
                                         "loc": loc})
                return
        if line.startswith("if __name__ == ") and ext == ".py":
            self.entrypoints.append({"unit": u["id"], "type": "cli", "method": "MAIN", "name": rel, "loc": loc})

    @staticmethod
    def next_def(lines: list[str], ln: int) -> str:
        for k in range(ln - 1, min(ln + 6, len(lines))):
            m = re.search(r"(?:def|function|func|fun|async\s+def|public|private|protected|static|async)\s+(?:[\w<>\[\],?]+\s+)*?(\w+)\s*\(", lines[k])
            if m and m.group(1) not in ("if", "for", "while", "switch", "return", "new"):
                return m.group(1)
            m = re.search(r"(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?\(", lines[k])
            if m:
                return m.group(1)
        return ""

    def imports_line(self, disp, ext, line, go_block):
        if ext == ".py":
            m = PY_IMPORT.match(line)
            if m:
                self.raw_imports.append((disp, "py", m.group(1) if m.group(1) is not None else m.group(3), m.group(2) or ""))
        elif ext in (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"):
            for m in JS_IMPORT.finditer(line):
                if m.group(1).startswith("."):
                    self.raw_imports.append((disp, "js", m.group(1), ""))
        elif ext in (".java", ".kt", ".scala", ".groovy"):
            m = JAVA_IMPORT.match(line)
            if m:
                self.raw_imports.append((disp, "java", m.group(1), ""))
        elif ext == ".go":
            if line.strip().startswith("import ") or go_block:
                m = GO_IMPORT_LINE.match(line)
                if m:
                    self.raw_imports.append((disp, "go", m.group(1), ""))
        elif ext == ".cs":
            m = CS_USING.match(line)
            if m:
                self.raw_imports.append((disp, "cs", m.group(1), ""))
        elif ext == ".rb":
            m = RB_REQ.match(line)
            if m:
                self.raw_imports.append((disp, "rb", m.group(1), ""))

    # ------------------------------------------------------------ manifests / infra
    def manifest(self, u, disp, fname, text):
        deps: list[str] = []
        if fname == "package.json":
            try:
                pj = json.loads(text)
                for k in ("dependencies", "devDependencies", "peerDependencies"):
                    deps += list((pj.get(k) or {}).keys())
                for s, cmd in (pj.get("scripts") or {}).items():
                    self.commands.append({"unit": u["id"], "purpose": self.purpose(s + " " + cmd), "command": f"npm run {s}",
                                          "detail": cmd[:160], "evidence": disp})
            except ValueError:
                pass
        elif fname in ("requirements.txt", "Pipfile", "setup.py", "setup.cfg", "pyproject.toml"):
            deps += re.findall(r"""^\s*['"]?([A-Za-z][\w.\-]+)(?:\[.*?\])?\s*(?:[<>=~!;'",]|$)""", text, re.M)
            if fname == "pyproject.toml":
                for m in re.finditer(r"^\s*([\w\-]+)\s*=\s*['\"]([\w.:\-]+)['\"]", text.split("[tool.poetry.scripts]")[-1][:2000] if "[tool.poetry.scripts]" in text else "", re.M):
                    self.commands.append({"unit": u["id"], "purpose": "run", "command": m.group(1), "detail": m.group(2), "evidence": disp})
                if "pytest" in text:
                    self.commands.append({"unit": u["id"], "purpose": "test", "command": "pytest", "detail": "pytest configured in pyproject", "evidence": disp})
        elif fname == "pom.xml":
            deps += re.findall(r"<artifactId>([\w.\-]+)</artifactId>", text)
            self.commands.append({"unit": u["id"], "purpose": "test", "command": "mvn test", "detail": "maven", "evidence": disp})
        elif fname.startswith("build.gradle"):
            deps += [d.split(":")[1] if d.count(":") >= 1 else d for d in re.findall(r"""(?:implementation|api|compile|testImplementation|runtimeOnly)\s*\(?\s*['"]([\w.\-]+:[\w.\-]+)""", text)]
            self.commands.append({"unit": u["id"], "purpose": "test", "command": "./gradlew test", "detail": "gradle", "evidence": disp})
        elif fname == "go.mod":
            deps += re.findall(r"^\s*(?:require\s+)?([\w.\-]+/[\w.\-/]+)\s+v", text, re.M)
            self.commands.append({"unit": u["id"], "purpose": "test", "command": "go test ./...", "detail": "go", "evidence": disp})
            m = re.search(r"^module\s+(\S+)", text, re.M)
            if m:
                u["go_module"] = m.group(1)
        elif fname == "Gemfile":
            deps += re.findall(r"""^\s*gem\s+['"]([\w\-]+)""", text, re.M)
            self.commands.append({"unit": u["id"], "purpose": "test", "command": "bundle exec rspec", "detail": "ruby", "evidence": disp})
        elif fname.endswith(".csproj"):
            deps += re.findall(r"""PackageReference\s+Include=['"]([\w.\-]+)""", text)
            self.commands.append({"unit": u["id"], "purpose": "test", "command": "dotnet test", "detail": ".NET", "evidence": disp})
        elif fname == "Cargo.toml":
            self.commands.append({"unit": u["id"], "purpose": "test", "command": "cargo test", "detail": "rust", "evidence": disp})
        elif fname == "Makefile":
            for m in re.finditer(r"^([A-Za-z][\w\-]*)\s*:(?!=)", text, re.M):
                if m.group(1) not in ("PHONY",):
                    self.commands.append({"unit": u["id"], "purpose": self.purpose(m.group(1)), "command": f"make {m.group(1)}", "detail": "", "evidence": disp})
        for d in deps:
            dl = d.lower()
            for cat, names in STACK_CATALOG.items():
                for n in names:
                    nl = n.lower()
                    if dl == nl or dl.startswith(nl + "-") or dl.startswith(nl + ".") or nl in dl and len(nl) > 4:
                        key = (cat, n, u["id"])
                        if key not in self.stack:
                            self.stack[key] = {"category": cat, "technology": n, "package": d, "unit": u["id"], "evidence": disp}
                        break

    @staticmethod
    def purpose(s: str) -> str:
        s = s.lower()
        for k, words in (("test", ("test", "spec", "jest", "pytest", "vitest")), ("e2e", ("e2e", "playwright", "cypress")),
                         ("lint", ("lint", "eslint", "flake", "ruff", "check", "fmt", "format", "typecheck", "mypy")),
                         ("build", ("build", "compile", "bundle", "package")), ("migrate", ("migrat", "db:", "alembic", "flyway")),
                         ("run", ("start", "serve", "dev", "run", "up"))):
            if any(w in s for w in words):
                return k
        return "other"

    def infra_file(self, disp, rel, fname, ext, text):
        if fname.startswith("Dockerfile"):
            self.infra["docker"].append({"file": disp, "base_images": re.findall(r"^FROM\s+(\S+)", text, re.M | re.I)[:5],
                                         "expose": re.findall(r"^EXPOSE\s+(.+)$", text, re.M | re.I)[:5]})
        elif re.search(r"(^|/)(docker-)?compose[\w.\-]*\.ya?ml$", rel):
            sec = text.split("services:", 1)[-1] if "services:" in text else ""
            for m in re.finditer(r"^  ([A-Za-z0-9][\w\-.]*):\s*$", sec, re.M):
                block = sec[m.end(): m.end() + 800]
                img = re.search(r"^\s{4}image:\s*(\S+)", block, re.M)
                self.infra["compose_services"].append({"name": m.group(1), "image": img.group(1) if img else "", "file": disp})
        elif ext in (".yaml", ".yml") and re.search(r"^kind:\s*(Deployment|StatefulSet|CronJob|Job|Service|Ingress|DaemonSet|ConfigMap)\s*$", text, re.M):
            for doc in text.split("\n---"):
                k = re.search(r"^kind:\s*(\w+)", doc, re.M)
                n = re.search(r"^\s{2}name:\s*(\S+)", doc, re.M)
                if k:
                    self.infra["k8s"].append({"kind": k.group(1), "name": n.group(1) if n else "", "file": disp,
                                              "schedule": (re.search(r"schedule:\s*['\"]?([^'\"\n]+)", doc) or [None, ""])[1]})
        if re.search(r"(^|/)\.github/workflows/|\.gitlab-ci\.ya?ml$|(^|/)Jenkinsfile$|azure-pipelines\.ya?ml$|(^|/)\.circleci/|bitbucket-pipelines\.yml$", rel):
            runs = [r.strip()[:140] for r in re.findall(r"^\s*(?:-\s*)?run:\s*\|?\s*(.+)$", text, re.M) if r.strip() not in ("|", ">")]
            self.infra["ci"].append({"file": disp, "runs": runs[:25]})
            for r in runs:
                if self.purpose(r) in ("test", "e2e", "lint", "build"):
                    self.commands.append({"unit": "ci", "purpose": self.purpose(r), "command": r, "detail": "CI", "evidence": disp})
        if ext == ".tf":
            for m in re.finditer(r'^resource\s+"(\w+)"\s+"(\w+)"', text, re.M):
                self.infra["terraform"].append({"type": m.group(1), "name": m.group(2), "file": disp})
        if fname in ("serverless.yml", "template.yaml"):
            self.infra["serverless"].append({"file": disp, "functions": re.findall(r"^  (\w[\w\-]*):\s*$", text.split("functions:", 1)[-1], re.M)[:30] if "functions:" in text else []})

    # ------------------------------------------------------------ import graph
    def resolve_imports(self):
        py_index: dict[str, str] = {}
        java_index: dict[str, str] = {}
        cs_ns: dict[str, set] = defaultdict(set)
        go_dirs: dict[str, set] = defaultdict(set)
        js_files = {f["abs"]: f["disp"] for f in self.files}
        for f in self.files:
            if f["ext"] == ".py":
                parts = f["rel"][:-3].split("/")
                if parts[-1] == "__init__":
                    parts = parts[:-1]
                for i in range(len(parts)):
                    py_index.setdefault(".".join(parts[i:]), f["disp"])
            elif f["ext"] in (".java", ".kt", ".scala", ".groovy", ".cs"):
                try:
                    head = Path(f["abs"]).read_text(encoding="utf-8", errors="ignore")[:4000]
                except OSError:
                    continue
                if f["ext"] == ".cs":
                    for m in CS_NS.finditer(head):
                        cs_ns[m.group(1)].add(f["disp"])
                else:
                    m = JAVA_PKG.search(head) or re.search(r"^\s*package\s+([\w.]+)", head, re.M)
                    if m:
                        java_index[m.group(1) + "." + Path(f["rel"]).stem] = f["disp"]
            elif f["ext"] == ".go":
                u = next((x for x in self.units if x["id"] == f["unit"]), None)
                if u and u.get("go_module"):
                    d = os.path.dirname(os.path.relpath(f["abs"], u["path"])).replace(os.sep, "/")
                    go_dirs[u["go_module"] + ("/" + d if d and d != "." else "")].add(f["disp"])
        for disp, lang, spec, extra in self.raw_imports:
            src = self.by_disp.get(disp)
            if not src:
                continue
            targets: set[str] = set()
            if lang == "py":
                if spec.startswith("."):
                    dots = len(spec) - len(spec.lstrip("."))
                    base = src["rel"].split("/")[:-1]
                    base = base[: len(base) - (dots - 1)] if dots > 1 else base
                    mod = spec.lstrip(".")
                    cands = [".".join(base + ([mod] if mod else []))]
                    if not mod:
                        cands += [".".join(base + [n.strip()]) for n in extra.replace("(", "").replace(")", "").split(",") if n.strip()]
                    for c in cands:
                        if c in py_index:
                            targets.add(py_index[c])
                else:
                    parts = spec.split(".")
                    for k in range(len(parts), 0, -1):
                        c = ".".join(parts[:k])
                        if c in py_index:
                            targets.add(py_index[c])
                            break
                    for n in extra.replace("(", "").replace(")", "").split(","):
                        c = spec + "." + n.strip()
                        if n.strip() and c in py_index:
                            targets.add(py_index[c])
            elif lang == "js":
                base = os.path.normpath(os.path.join(os.path.dirname(src["abs"]), spec))
                for suf in ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".vue", "/index.ts", "/index.tsx", "/index.js"):
                    if base + suf in js_files:
                        targets.add(js_files[base + suf])
                        break
            elif lang == "java":
                if spec in java_index:
                    targets.add(java_index[spec])
                elif spec.rsplit(".", 1)[0] in java_index:
                    targets.add(java_index[spec.rsplit(".", 1)[0]])
            elif lang == "cs":
                targets |= set(list(cs_ns.get(spec, ()))[:3])
            elif lang == "go":
                targets |= set(list(go_dirs.get(spec, ()))[:1])
            elif lang == "rb":
                base = os.path.normpath(os.path.join(os.path.dirname(src["abs"]), spec))
                for suf in ("", ".rb"):
                    if base + suf in js_files:
                        targets.add(js_files[base + suf])
            targets.discard(disp)
            self.imports[disp] |= targets

    def graph_outputs(self) -> dict:
        edges = Counter()
        for a, bs in self.imports.items():
            ma = self.by_disp[a]["module"]
            for b in bs:
                mb = self.by_disp[b]["module"]
                if ma != mb and not self.by_disp[a]["test"]:
                    edges[(ma, mb)] += 1
        unit_edges = Counter()
        for (a, b), c in edges.items():
            ua, ub = a.split("::")[0], b.split("::")[0]
            if ua != ub:
                unit_edges[(ua, ub)] += c
        # pagerank on non-test file graph
        nodes = [f["disp"] for f in self.files if not f["test"] and f["ext"] in CODE_EXT]
        idx = {n: i for i, n in enumerate(nodes)}
        out_links = [[idx[b] for b in self.imports.get(n, ()) if b in idx] for n in nodes]
        n = len(nodes) or 1
        pr = [1.0 / n] * n
        for _ in range(30):
            new = [0.15 / n] * n
            dangling = sum(pr[i] for i in range(len(nodes)) if not out_links[i])
            for i, outs in enumerate(out_links):
                if outs:
                    share = 0.85 * pr[i] / len(outs)
                    for j in outs:
                        new[j] += share
            pr = [v + 0.85 * dangling / n for v in new]
        indeg = Counter(b for a in nodes for b in self.imports.get(a, ()) if b in idx)
        rank = sorted(({"file": nodes[i], "score": round(pr[i] * n, 3), "imported_by": indeg[nodes[i]],
                        "imports": len(out_links[i])} for i in range(len(nodes))), key=lambda x: -x["score"])
        # strongly connected components (module cycles)
        cycles = self.module_cycles(edges)
        # module records
        mods: dict[str, dict] = {}
        for f in self.files:
            m = mods.setdefault(f["module"], {"id": f["module"], "unit": f["unit"], "name": f["module"].split("::", 1)[1],
                                              "files": 0, "loc": 0, "test_files": 0, "sample": f["rel"]})
            m["files"] += 1
            if f["ext"] in CODE_EXT:
                m["loc"] += f["lines"]
            m["test_files"] += f["test"]
        # test map
        test_map = []
        for f in self.files:
            if f["test"]:
                cov = sorted(b for b in self.imports.get(f["disp"], ()) if not self.by_disp[b]["test"])
                if cov:
                    test_map.append({"test": f["disp"], "covers": cov[:40]})
        return {"module_edges": [{"from": a, "to": b, "count": c} for (a, b), c in edges.most_common(2000)],
                "unit_edges": [{"from": a, "to": b, "count": c, "type": "import"} for (a, b), c in unit_edges.most_common()],
                "file_rank": rank[:300], "module_cycles": cycles, "modules": sorted(mods.values(), key=lambda m: -m["loc"]),
                "test_map": test_map}

    @staticmethod
    def module_cycles(edges: Counter) -> list[list[str]]:
        g: dict[str, list[str]] = defaultdict(list)
        for (a, b) in edges:
            g[a].append(b)
        index, low, stack, on, res, counter = {}, {}, [], set(), [], [0]
        sys.setrecursionlimit(max(10000, sys.getrecursionlimit()))

        def strong(v):
            index[v] = low[v] = counter[0]
            counter[0] += 1
            stack.append(v)
            on.add(v)
            for w in g.get(v, ()):
                if w not in index:
                    strong(w)
                    low[v] = min(low[v], low[w])
                elif w in on:
                    low[v] = min(low[v], index[w])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                if len(comp) > 1:
                    res.append(sorted(comp))

        for v in list(g):
            if v not in index:
                strong(v)
        return res[:50]

    # ------------------------------------------------------------ git history
    def git_history(self) -> dict:
        out = {"available": False}
        if self.args.no_git:
            return out
        churn: Counter = Counter()
        authors: dict[str, set] = defaultdict(set)
        last: dict[str, str] = {}
        pairs: Counter = Counter()
        heads = []
        for root in self.roots:
            head = git(root, "rev-parse", "HEAD")
            if not head:
                continue
            out["available"] = True
            br = git(root, "rev-parse", "--abbrev-ref", "HEAD") or ""
            heads.append({"repo": root.name, "commit": head.strip(), "branch": br.strip()})
            prefix = (git(root, "rev-parse", "--show-prefix") or "").strip()
            log = git(root, "log", f"--since={self.args.git_days}.days", "--no-merges", "--name-only",
                      "--pretty=format:@@%H|%ad|%an", "--date=short", "--", ".", timeout=300) or ""
            commit_files: list[str] = []
            author = date = ""

            def flush():
                tracked = [f for f in commit_files if f in self.by_disp and not self.by_disp[f]["test"]]
                if 1 < len(tracked) <= 25:
                    for i in range(len(tracked)):
                        for j in range(i + 1, len(tracked)):
                            pairs[tuple(sorted((tracked[i], tracked[j])))] += 1

            for line in log.splitlines():
                if line.startswith("@@"):
                    flush()
                    commit_files = []
                    _, date, author = (line[2:].split("|") + ["", "", ""])[:3]
                    continue
                path = line.strip()
                if not path:
                    continue
                if prefix and path.startswith(prefix):
                    path = path[len(prefix):]
                d = self.disp(root, path)
                commit_files.append(d)
                churn[d] += 1
                authors[d].add(hash(author))
                last.setdefault(d, date)
            flush()
        out["heads"] = heads
        out["window_days"] = self.args.git_days
        out["churn"] = [{"file": f, "commits": c, "authors": len(authors[f]), "last_change": last.get(f, "")}
                        for f, c in churn.most_common(500) if f in self.by_disp]
        out["co_change"] = [{"a": a, "b": b, "count": c, "crosses_units": self.by_disp[a]["unit"] != self.by_disp[b]["unit"],
                             "crosses_modules": self.by_disp[a]["module"] != self.by_disp[b]["module"]}
                            for (a, b), c in pairs.most_common(200) if c >= 3]
        return out

    # ------------------------------------------------------------ outputs
    def run(self):
        self.out = Path(self.args.out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.scan()
        self.resolve_imports()
        graph = self.graph_outputs()
        hist = self.git_history()
        churn = {c["file"]: c["commits"] for c in hist.get("churn", [])}

        def score(c: Counter) -> int:
            bonus = 3 if ("status_write" in c and ("status_branch" in c or "enum_def" in c)) else 0
            bonus += 2 if ("retry_lease" in c or "timer" in c) and ("status_write" in c or "nullable_ts" in c) else 0
            bonus += 2 if ("event_consume" in c and "status_write" in c) else 0
            return len(c) * 4 + bonus + min(sum(c.values()), 40) // 4

        hot_files = sorted(({"file": f, "score": score(c), "churn": churn.get(f, 0), "kinds": dict(c)}
                            for f, c in self.signal_kinds_file.items() if len(c) >= 2), key=lambda x: -(x["score"] + min(x["churn"], 30)))
        hot_units = sorted(({"unit": u, "score": score(c), "kinds": dict(c)} for u, c in self.signal_kinds_unit.items()), key=lambda x: -x["score"])
        msg = {k: {kk: sorted(vv) for kk, vv in v.items()} for k, v in sorted(self.msg.items())}
        for v in msg.values():
            v["orphan_hint"] = ("no_consumer_in_scope" if v["producers"] and not v["consumers"]
                                else "no_producer_in_scope" if v["consumers"] and not v["producers"] else None)
        units_out = []
        for u in sorted(self.units, key=lambda x: x["path"]):
            units_out.append({"id": u["id"], "path": u["rel"], "repo": u["repo"], "build": u["build"], "manifests": u["manifests"],
                              "kind": self.classify_unit(u), "files": u["files"], "code_files": u["code_files"], "loc": u["loc"],
                              "test_files": u["test_files"], "languages": dict(u["langs"].most_common(6)),
                              "stack": sorted({s["technology"] for s in self.stack.values() if s["unit"] == u["id"]})})
        seen_cmd = set()
        commands = []
        for c in self.commands:
            k = (c["unit"], c["command"])
            if k not in seen_cmd:
                seen_cmd.add(k)
                commands.append(c)
        scout = {
            "scout_version": VERSION, "generated_at": now_iso(),
            "roots": [str(r) for r in self.roots], "git": {k: v for k, v in hist.items() if k in ("available", "heads", "window_days")},
            "units": units_out, "modules": graph["modules"],
            "stack": sorted(self.stack.values(), key=lambda s: (s["category"], s["technology"])),
            "entrypoints": self.entrypoints[:5000],
            "tables": sorted(({"name": t["name"], "locs": t["locs"][:10], "units": sorted(t["units"])} for t in self.tables.values()), key=lambda t: t["name"]),
            "messaging": msg,
            "tests": {"frameworks": {k: sorted(v) for k, v in self.test_frameworks.items()},
                      "files": [f["disp"] for f in self.files if f["test"]][:5000], "fixtures": self.fixtures[:2000], "test_map": graph["test_map"][:3000]},
            "config": {"env": [{"name": k, "locs": sorted(v)[:10]} for k, v in sorted(self.env.items())],
                       "flags": [{"name": k, "locs": sorted(v)[:10]} for k, v in sorted(self.flags.items())]},
            "observability": {"log_statements": self.n_logs,
                              "metrics": [{"name": k, "locs": sorted(v)[:5]} for k, v in sorted(self.metrics.items())],
                              "spans": [{"name": k, "locs": sorted(v)[:5]} for k, v in sorted(self.spans.items())],
                              "error_classes": [{"name": k, "loc": v} for k, v in sorted(self.err_classes.items())],
                              "error_codes": [{"code": k, "locs": sorted(v)[:5]} for k, v in sorted(self.err_codes.items())]},
            "external_hosts": [{"host": k, "locs": sorted(v)[:10]} for k, v in sorted(self.hosts.items(), key=lambda kv: -len(kv[1]))][:200],
            "workflow_files": self.workflow_files[:200],
            "infra": self.infra, "commands": commands[:400],
            "graph": {"module_edges": graph["module_edges"], "unit_edges": graph["unit_edges"], "file_rank": graph["file_rank"],
                      "module_cycles": graph["module_cycles"]},
            "history": {"churn": hist.get("churn", []), "co_change": hist.get("co_change", [])},
            "hotspots": {"files": hot_files[:500], "units": hot_units},
            "counts": {"files": len(self.files), "code_files": sum(1 for f in self.files if f["ext"] in CODE_EXT),
                       "test_files": sum(1 for f in self.files if f["test"]), "loc": sum(f["lines"] for f in self.files if f["ext"] in CODE_EXT),
                       "signal_hits": self.n_signals, "log_statements": self.n_logs, "entrypoints": len(self.entrypoints),
                       "tables": len(self.tables), "messaging_names": len(msg)},
        }
        (self.out / "scout.json").write_text(json.dumps(scout, indent=1))
        c = scout["counts"]
        lines = [f"system-context-map scout {VERSION}  roots: {', '.join(map(str, self.roots))}",
                 f"files {c['files']} (code {c['code_files']}, tests {c['test_files']}, loc {c['loc']})  units {len(units_out)}  modules {len(graph['modules'])}",
                 f"entrypoints {c['entrypoints']}  tables {c['tables']}  topics {c['messaging_names']}  signal hits {c['signal_hits']}  log stmts {c['log_statements']}",
                 f"stack: {', '.join(sorted({s['technology'] for s in scout['stack']}))[:400]}",
                 f"git: {'yes' if hist.get('available') else 'no'}  module cycles: {len(graph['module_cycles'])}", "", "top state-machine hotspot files:"]
        lines += [f"  {f['score']:>4} churn={f['churn']:<4} {f['file']}  {sorted(f['kinds'])}" for f in hot_files[:25]]
        lines += ["", "most important files (pagerank):"] + [f"  {r['score']:>7}  {r['file']}" for r in graph["file_rank"][:15]]
        (self.out / "summary.txt").write_text("\n".join(lines) + "\n")
        print("\n".join(lines))

    @staticmethod
    def classify_unit(u: dict) -> str:
        p = u["path"].lower()
        b = set(u["build"])
        if "helm" in b or any(k in p for k in ("/infra", "/deploy", "terraform", "/k8s", "/charts")):
            return "infra"
        if any(k in p for k in ("frontend", "/web", "/ui", "/client", "dashboard", "/spa")):
            return "frontend"
        if any(k in p for k in ("/lib", "/libs", "/common", "/shared", "/packages/", "/sdk")):
            return "library"
        if any(k in p for k in ("worker", "/job", "cron", "consumer", "batch")):
            return "job"
        return "service" if b else "unknown"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", action="append", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", action="append", default=[])
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--files-from")
    ap.add_argument("--max-file-kb", type=int, default=512)
    ap.add_argument("--git-days", type=int, default=365)
    ap.add_argument("--no-git", action="store_true")
    ap.add_argument("--config", help="system-map.config.json (exclude/only lists are merged in)")
    args = ap.parse_args()
    if args.config and Path(args.config).exists():
        cfg = json.loads(Path(args.config).read_text())
        args.exclude += cfg.get("exclude", [])
        args.only += cfg.get("only", [])
    Scout(args).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
