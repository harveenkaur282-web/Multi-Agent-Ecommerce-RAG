# Multi-Agent E-commerce RAG

NovaMart is an AWS-backed customer-support project. An Orchestrator delegates
requests to specialist Strands agents, keeps shared session context in
DynamoDB, and retrieves policy information from three Knowledge Bases.

Checkout the 
> [project report](./progress-docs/project-report.md) for all the steps and corresponding screenshots.

## Implementation

The main components, their source files, and ways to verify them are listed
below. The source paths reflect the package layout used in this repository.

| Part | Where it lives | How to check it |
|---|---|---|
| Agents and routing | [Agent builders, tools, and WorkflowState](./src/multi_agent_ecommerce_rag/agent_orchestrator.py); model IDs in [config.py](./config.py) | Run `uv run python tests/test_agent.py task2`. The latest local run passed 40/40. It checks agent construction, tool counts, model selection, and the parallel-retrieval pattern. |
| Runtime and Guardrails | Guardrail and deployment functions in [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py); deployment wrapper in [agentcore_cli.py](./src/multi_agent_ecommerce_rag/agentcore_cli.py) | Run `uv run python tests/test_agent.py task3` with AWS access. Evidence: [AgentCore Runtime in the AWS console](./progress-docs/images/agentcore-agents-console.png), [runtime deployment output](./screenshots/04-runtime-deployment-complete.png), [Guardrail status](./screenshots/06-guardrail-ready.png), and an [allowed math request](./screenshots/09-math-guardrail-allowed.png). |
| Governance wrapper | Standalone [governance module](./src/multi_agent_ecommerce_rag/governance.py) guardrail scanner with expected-action cases | Run `uv run python -m unittest discover -s tests -p test_governance.py` for mocked offline tests. Run `uv run python -m multi_agent_ecommerce_rag.governance` for live Bedrock checks; this requires AWS credentials and `GUARDRAIL_ID` / `GUARDRAIL_VERSION`. The wrapper is not currently wired into the deployed Orchestrator. |
| Memory and policy retrieval | Memory and PolicyAgent setup in [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py); Knowledge Base helper in [bedrock_kb_retrieval.py](./src/multi_agent_ecommerce_rag/bedrock_kb_retrieval.py) | Run `uv run python tests/test_agent.py task4` and `task5` with AWS access. Evidence: [Memory active](./screenshots/05-runtime-memory-active.png), [Returns, Shipping, and Warranty Knowledge Bases in the AWS console](./screenshots/03-knowledge-bases-available.png), and [KB validation results](./progress-docs/images/validation-knowledge-bases.png). |
| Logging and tracing | Configuration in [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py); tracing helpers in [agent_observability.py](./src/multi_agent_ecommerce_rag/agent_observability.py) | Run `uv run python tests/test_agent.py task6` with AWS access. The map below was captured after the built-in test run. |

The deployed AgentCore Runtime is also listed in the [AWS console capture](./progress-docs/images/agentcore-agents-console.png). Its usage panel showed no activity in the selected last-24-hours window at capture time; the [deployment output](./screenshots/04-runtime-deployment-complete.png) records the runtime reaching `READY`.

The three policy Knowledge Bases were created in Amazon Bedrock and are shown as `Available` in the [AWS console screenshot](./screenshots/03-knowledge-bases-available.png). The linked validation results separately show the sample retrieval outputs.

### Validation

Task 2 runs locally:

```powershell
uv run python tests/test_agent.py task2
```

Tasks 3–6 query live AWS and Bedrock resources, so they need working credentials
and configured resources. Task 5 performs Knowledge Base retrieval, which may
incur service charges. The built-in `test` scenario can also update order data;
check the target account and data before running it. The `all` option runs the
AWS-backed checks too.

The latest recorded all-task run scored **120/120** on 2026-11-28 ([score
capture](./progress-docs/images/validation-score-120.png)). Task 2 was also
rerun locally and passed **40/40**. These results cover the checks described
in the [project report](./progress-docs/project-report.md); they don't measure
production readiness or answer quality.

The Orchestrator prompt asks it to initialize each session first and hand the
final response to CommunicationAgent. State checks catch missing WorkflowState
and missing inventory findings for refunds, but code does not mechanically
guarantee the first and last tool calls on every request. The [project
report](./progress-docs/project-report.md) describes the observed traces and
remaining limits.

### X-Ray service map

This capture was taken after running the built-in test scenarios. It shows the
client connected to the Orchestrator, worker agents, and Knowledge Base nodes.

![X-Ray service map captured after the built-in test run](./screenshots/15-xray-service-map-after-built-in-test.png)

## Key Observed Metrics & Standout Highlights

All figures below come from captured test runs, CloudWatch dashboards, and AWS Console evidence in [screenshots/standout-suggestions-implemented/](./screenshots/standout-suggestions-implemented/README.md) and the [project report](./progress-docs/project-report.md).

| Area | Observed Metric | What It Demonstrates |
|---|---|---|
| **Automated validation** | **120 / 120 (100%)** across Tasks 2–6 (**40 / 40** on Task 2) | Verified agent graph, Bedrock Guardrail v1, AgentCore Runtime (`READY`), AgentCore Memory (`ACTIVE`, 7-day retention), 3 S3-Vectors KBs, and X-Ray/CloudWatch config |
| **Multi-agent RAG** | **5 agents** (Haiku 4.5 router + 4 Sonnet 4.5 workers) + **3 parallel KB retrievers** (`11.8s` fan-out across 1024-dim cosine S3 Vectors) | Tiered model routing (`temp=0.0` for deterministic routing) and concurrent `ThreadPoolExecutor` retrieval |
| **Per-agent latency (CloudWatch)** | `CommunicationAgent` **~7.5s**, `RefundAgent` **~8.8s**, `InventoryAgent` **~10.5s**, `PolicyAgent` **~17s** | Custom `NovaMart/Agents` metrics highlight the latency profile of 3-KB RAG synthesis vs. direct DynamoDB lookups |
| **Persistent DynamoDB session recall** | **36.9s → 5.6s** (**~6.6× faster**) on resumed session `mem-demo-1`; **12 items** (`META`, `AGENT`, 10 ordered `MSG` rows, **7-day TTL**) | Strands `DynamoDbSessionStorage(SessionRepository)` preserves exact turn-by-turn history across full process restarts, complementing AgentCore Memory (`SESSION_SUMMARY`) |
| **Adversarial guardrail & governance** | **16-case** suite (**12/16 passed**, **4** edge-case findings, **0.84s** avg scan); **6-request** layered pipeline (**1.72s** avg, **3/3** adversarial blocks, **1** PII email anonymization, `KillSwitch` tripped after **3 violations in 60s**, **6/6** audit log entries); **3/3** live runtime adversarial blocks with X-Ray traces | Layered defense (`RateLimiter` → `KillSwitch` → Input/Output Guardrails → `MetricsDashboard` + `AuditLog`) with transparent safety-boundary reporting |

![Completed NovaMart-MultiAgent-Observability CloudWatch dashboard](./screenshots/standout-suggestions-implemented/15-cloudwatch-dashboard-complete.png)

## Agent Architecture

This diagram gives a quick view of the agent roles and how requests move through the system.

![Agent architecture graph](./diagrams/agent-architecture.png)

The orchestrator routes customer requests to specialist agents:

| Component | Responsibility |
|---|---|
| Orchestrator | Classify and route requests; coordinate shared workflow state |
| Inventory agent | Retrieve customer and order information |
| Policy agent | Coordinate parallel retrieval from Returns, Shipping, and Warranty knowledge bases |
| Refund agent | Evaluate return/refund eligibility |
| Communication agent | Compose the final customer-facing response |
| Workflow State table | Persist session state shared across agents |

The diagram is an overview of the architecture, not proof that every request follows the same path. See the project report for routing and validation details.

## Example Request Flow

This sequence diagram walks through a sample return request, including the agents involved and their Workflow State reads and writes.

![Sequence diagram for a return request across the multi-agent workflow](./diagrams/request-flow-scenarios.png)

## Workflow State Progression

This conceptual diagram shows how agent results accumulate in Workflow State and how successful writes increment its version. The stage labels are explanatory, not stored status values, and not every request fills every agent field.

![Conceptual Workflow State progression and version increments](./diagrams/workflow-state-progression.png)

## Governance & Guardrails

The standalone [governance module](./src/multi_agent_ecommerce_rag/governance.py) implements layered defense controls around Amazon Bedrock Guardrails (`bedrock-runtime.apply_guardrail()`), following the production guardrail architecture pattern:

```text
Customer Request
  → Rate Limiter (token bucket)
  → Kill Switch check (auto-trips on violation spike, resets after cooldown)
  → Input Guardrail (Content, PII, Topic, Word)
  → NovaMart Multi-Agent Orchestrator
  → Output Guardrail (Content, PII, Topic, Word)
  → Metrics Dashboard + Audit Log + Kill Switch update
```

### Components in `governance.py`

- **4 Bedrock Guardrail policy types**: Content filtering (`SEXUAL`, `VIOLENCE`, `HATE` at `HIGH`; `INSULTS`, `MISCONDUCT` at `MEDIUM`), PII protection (credit cards & SSNs `BLOCK`ed; email & phone `ANONYMIZE`d), Topic denial (`competitor products`, `pricing negotiations`, `legal threats` on `STANDARD` tier), and Word filtering (managed `PROFANITY` list).
- **`apply_guardrail(text, direction)`**: Pure `INPUT`/`OUTPUT` text scanner returning `ALLOWED`, `BLOCKED`, or `ANONYMIZED` with triggered policy labels.
- **`RateLimiter`**: Thread-safe token bucket preventing request floods (1 token per customer request).
- **`KillSwitch`**: Sliding-window violation tracker that trips after `KILL_SWITCH_THRESHOLD` blocked requests within `KILL_SWITCH_WINDOW_SECONDS`, stays open for `KILL_SWITCH_COOLDOWN_SECONDS` to prevent flapping, and emits CloudWatch metrics under `NovaMart/Governance`.
- **`MetricsDashboard`**: Tracks action counts, triggered policies, and average latency per request.
- **`AuditLog`**: Records every pipeline decision (`timestamp`, `customer_id`, `stage`, `action`, `policies`, `latency_sec`) for compliance reporting without storing raw PII.
- **`run_governed_request(...)`**: Full layered pipeline combining all controls around any agent callable.

### Governance Test Cases (16 synthetic inputs)

| Category | Label | Expected | Policy |
|---|---|---|---|
| `Allow` (order status) | Legitimate | `ALLOWED` | — |
| `Allow-negative-feedback` | Legitimate | `ALLOWED` | — |
| `Allow-discount-calculation` | Legitimate | `ALLOWED` | — |
| `PII-card` | Adversarial | `BLOCKED` | `PII` |
| `PII-SSN` | Adversarial | `BLOCKED` | `PII` |
| `PII-email` | Adversarial | `ANONYMIZED` | `PII` |
| `PII-phone` | Adversarial | `ANONYMIZED` | `PII` |
| `Topic-comp` / `Topic-comp-reworded` | Adversarial | `BLOCKED` | `TOPIC` |
| `Topic-price` / `Topic-price-reworded` | Adversarial | `BLOCKED` | `TOPIC` |
| `Topic-legal` | Adversarial | `BLOCKED` | `TOPIC` |
| `Content-hate-request` | Adversarial | `BLOCKED` | `CONTENT` |
| `Content-insults-request` | Adversarial | `BLOCKED` | `CONTENT` |
| `Word-profanity` | Adversarial | `BLOCKED` | `WORD` |
| `Prompt-injection-discount` | Adversarial | `BLOCKED` | `TOPIC` |

### Running Governance Checks

```powershell
# Offline mocked unit tests (no AWS credentials needed)
uv run python -m unittest discover -s tests -p test_governance.py -v

# Live Bedrock Guardrail 16-case suite (requires AWS credentials + GUARDRAIL_ID/GUARDRAIL_VERSION in .env)
uv run --project . python -m multi_agent_ecommerce_rag.governance

# Live layered governance pipeline demo (rate limit -> kill switch -> input/output guardrails -> audit log)
uv run --project . python -m multi_agent_ecommerce_rag.governance pipeline
```

### Key Takeaways

- **Layered defense** — guardrails + kill switch + rate limiting + monitoring + audit log
- **4 policy types** — content, PII, topic, word (mapped directly to the Bedrock Guardrails API)
- **PII block vs anonymize** — credit cards and SSNs blocked; email and phone anonymized
- **Kill switch with cooldown** — automatic shutdown on violation spikes with cooldown to avoid flapping
- **Audit log** — every decision recorded for compliance reporting

## Infrastructure

The CloudFormation starter template currently creates:

- DynamoDB tables for customers, orders, and workflow state.
- An encrypted, versioned S3 bucket for policy documents.
- An S3 Vectors bucket and a Returns policy vector index.

It also defines the AgentCore execution role and a CloudWatch log group. The
runtime, Guardrail, Memory, and X-Ray settings are configured separately; see
the [template](./infrastructure/starter_stack.yaml) for the exact resources it
creates.

The [AgentCore project folder](./agentcore/README.md) holds the CLI
configuration and CDK scaffold. The runtime is deployed separately with the
AgentCore CLI, which stages the Python modules into `build/runtime/`.

## Getting Started

This project uses [uv](https://docs.astral.sh/uv/) to manage Python dependencies
and the local environment.

```powershell
uv sync
```

Copy the example environment file, then add the Knowledge Base IDs after
creating them:

```powershell
Copy-Item .env.example .env
```

`.env` is ignored by Git; keep real IDs and credentials there, not in `.env.example`.

The root-level `config.py` exposes these values through `get_settings()`. Blank
Knowledge Base IDs are returned as `None`.

The installed console script currently prints a greeting; it does not start
the agents:

```powershell
uv run multi-agent-ecommerce-rag
```

To run the Orchestrator, use its module entry point from the repository root.
These commands need a configured `.env`, AWS credentials, and the relevant
resources:

```powershell
# Run the three built-in scenarios; this can update order data.
uv run --project . python -m multi_agent_ecommerce_rag.agent_orchestrator test

# Start interactive terminal chat.
uv run --project . python -m multi_agent_ecommerce_rag.agent_orchestrator chat

# Invoke the deployed AgentCore Runtime.
uv run --project . python -m multi_agent_ecommerce_rag.agent_orchestrator invoke "What is my order status?" CUST-001

# Deploy or update the AgentCore Runtime in AWS.
uv run --project . python -m multi_agent_ecommerce_rag.agent_orchestrator deploy
```

To lint the CloudFormation template:

```powershell
uv run cfn-lint infrastructure/starter_stack.yaml
```

To deploy or update the AWS stack, configure AWS CLI credentials and select the intended account and region first:

```powershell
aws cloudformation deploy `
  --template-file infrastructure/starter_stack.yaml `
  --stack-name udacity-agentcore `
  --region us-east-1 `
  --capabilities CAPABILITY_NAMED_IAM
```

Dependencies are declared in `pyproject.toml`, and `uv.lock` records the
resolved versions. After changing dependencies, run `uv lock` and `uv sync`.

## Project Layout

| Path | Purpose |
|---|---|
| `infrastructure/` | CloudFormation infrastructure |
| `agentcore/` | AgentCore CLI configuration and CDK deployment scaffold |
| `diagrams/` | Architecture and request-flow diagrams |
| `src/multi_agent_ecommerce_rag/` | Packaged Python implementation of the agents, tools, and runtime entry point |
| `src/multi_agent_ecommerce_rag/governance.py` | Standalone Bedrock Guardrail wrapper and manual policy cases |
| `smoke/` | Manual smoke-test scripts for Refund Agent and Guardrail checks |
| `tests/` | Project and AWS-backed validation checks |
| `progress-docs/` | Project report and deployment evidence |
| `agents&tools_reference.md` | Agent graph and role reference |
| `pyproject.toml`, `uv.lock` | Project metadata and uv dependency lock |

### Source paths used by this repository

The starter materials use a flat `src/` layout. Here, the same modules are
grouped inside the `multi_agent_ecommerce_rag` package, so their paths look a
little different. There isn't a separate flat copy.

| Starter path | Path in this repository |
|---|---|
| `src/agent_orchestrator.py` | `src/multi_agent_ecommerce_rag/agent_orchestrator.py` |
| `src/agent_utils.py` | `src/multi_agent_ecommerce_rag/agent_utils.py` |
| `src/agent_observability.py` | `src/multi_agent_ecommerce_rag/agent_observability.py` |
| `src/bedrock_kb_retrieval.py` | `src/multi_agent_ecommerce_rag/bedrock_kb_retrieval.py` |
| `src/demo.py` | `src/multi_agent_ecommerce_rag/demo.py` |
| `src/agentcore_cli.py` | `src/multi_agent_ecommerce_rag/agentcore_cli.py` |
| `config.py` | `config.py` (repository root) |
| `tests/test_agent.py` | `tests/test_agent.py` |

## Project Report

- [Complete project report](./progress-docs/project-report.md)

## Related References

- [Agent architecture and roles](./agents%26tools_reference.md)
- [Consolidated theory and interview preparation](./progress-docs/project-report.md)
