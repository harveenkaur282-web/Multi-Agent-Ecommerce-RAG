# Multi-Agent E-commerce RAG

NovaMart is a customer-support system built on AWS with the Strands Agents SDK and Amazon Bedrock AgentCore. An Orchestrator (Claude Haiku 4.5) routes incoming requests to four specialist agents (Claude Sonnet 4.5), keeps shared workflow state in DynamoDB, and searches three Bedrock Knowledge Bases in parallel for policy questions.

![NovaMart Multi-Agent E-commerce RAG Demo](./screenshots/novamart-demo-showcase.gif?v=3)

### Navigation

| Area | Code | Evidence / Screenshots |
|---|---|---|
| **Multi-agent graph & routing** | [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py), [config.py](./config.py) | [120/120 validation](./screenshots/02-tasks-passed-120-of-120.png), [demo & test captures](./screenshots/README.md) |
| **Bedrock Guardrail & AgentCore Runtime** | [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py), [agentcore_cli.py](./src/multi_agent_ecommerce_rag/agentcore_cli.py) | [Runtime `READY`](./screenshots/04-runtime-deployment-complete.png), [Guardrail v1](./screenshots/06-guardrail-ready.png), [allowed math invoke](./screenshots/09-math-guardrail-allowed.png) |
| **AgentCore Memory & 3 Knowledge Bases** | [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py), [bedrock_kb_retrieval.py](./src/multi_agent_ecommerce_rag/bedrock_kb_retrieval.py) | [Memory `ACTIVE`](./screenshots/05-runtime-memory-active.png), [3 KBs `Available`](./screenshots/03-knowledge-bases-available.png) |
| **Observability & X-Ray tracing** | [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py), [agent_observability.py](./src/multi_agent_ecommerce_rag/agent_observability.py) | [X-Ray Service Map (captured after the built-in `test` run)](./screenshots/15-xray-service-map-after-built-in-test.png), [CloudWatch dashboard](./screenshots/standout-suggestions-implemented/15-cloudwatch-dashboard-complete.png) |
| **Layered governance & adversarial tests** | [governance.py](./src/multi_agent_ecommerce_rag/governance.py), [smoke_tests/](./smoke_tests/) | [16-case suite](./screenshots/standout-suggestions-implemented/01-governance-16-cases.jpg), [pipeline & kill switch](./screenshots/standout-suggestions-implemented/02-governance-pipeline-demo.jpg), [blocked runtime calls](./screenshots/standout-suggestions-implemented/README.md) |
| **Persistent DynamoDB session memory** | [session_storage.py](./src/multi_agent_ecommerce_rag/session_storage.py) | [agent-sessions table & recall](./screenshots/standout-suggestions-implemented/13-agent-sessions-explore-items.jpg), [full walkthrough](./screenshots/standout-suggestions-implemented/README.md) |
| **Streamlit web UI** | [app.py](./app.py) | [Live chat UI](./screenshots/standout-suggestions-implemented/16.2-streamlit-order-status.jpg) |
| **Infrastructure & full report** | [starter_stack.yaml](./infrastructure/starter_stack.yaml), [tests/test_agent.py](./tests/test_agent.py) | [Project report](./progress-docs/project-report.md) |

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

## Implementation

The main components, their source files, and ways to verify them are listed below. The source paths reflect the package layout used in this repository.

| Part | Where it lives | How to check it |
|---|---|---|
| Agents and routing | [Agent builders, tools, and WorkflowState](./src/multi_agent_ecommerce_rag/agent_orchestrator.py); model IDs in [config.py](./config.py) | Run `uv run python tests/test_agent.py task2`. Passes **40/40**, checking agent construction, tool counts, model selection, and parallel retrieval. |
| Runtime and Guardrails | Guardrail and deployment functions in [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py); deployment wrapper in [agentcore_cli.py](./src/multi_agent_ecommerce_rag/agentcore_cli.py) | Run `uv run python tests/test_agent.py task3` with AWS access. Evidence: [runtime deployment output](./screenshots/04-runtime-deployment-complete.png), [Guardrail status](./screenshots/06-guardrail-ready.png), and an [allowed math request](./screenshots/09-math-guardrail-allowed.png). |
| Layered Governance | [governance.py](./src/multi_agent_ecommerce_rag/governance.py) (`apply_guardrail`, `RateLimiter`, `KillSwitch`, `MetricsDashboard`, `AuditLog`, `run_governed_request`) | Run `uv run --project . python -m multi_agent_ecommerce_rag.governance` (16-case suite) or `... governance pipeline` (layered demo) with AWS credentials. |
| Persistent Session Memory | [session_storage.py](./src/multi_agent_ecommerce_rag/session_storage.py) (`DynamoDbSessionStorage` + `RepositorySessionManager`) wired into `OrchestratorAgent` and `run_chat()` | Start `chat` with a Session ID (e.g., `mem-demo-1`), quit, and resume the same Session ID to verify cross-restart recall from DynamoDB `agent-sessions`. |
| Memory and policy retrieval | Memory and PolicyAgent setup in [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py); KB helper in [bedrock_kb_retrieval.py](./src/multi_agent_ecommerce_rag/bedrock_kb_retrieval.py) | Run `uv run python tests/test_agent.py task4` and `task5` with AWS access. Evidence: [Memory active](./screenshots/05-runtime-memory-active.png) and [Knowledge Bases available](./screenshots/03-knowledge-bases-available.png). |
| Logging, tracing & dashboard | Configuration & custom CloudWatch metrics in [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py) and [governance.py](./src/multi_agent_ecommerce_rag/governance.py); tracing helpers in [agent_observability.py](./src/multi_agent_ecommerce_rag/agent_observability.py) | Run `uv run python tests/test_agent.py task6` with AWS access. See the X-Ray service map and `NovaMart-MultiAgent-Observability` CloudWatch dashboard below. |
| Interactive Web UI | [app.py](./app.py) (Streamlit frontend calling `invoke_agent()`) | Run `uv run --with streamlit streamlit run app.py` with AWS credentials. |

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

The all-task validation run scored **120/120** ([score
capture](./progress-docs/images/validation-score-120.png)), and Task 2 passes **40/40** locally. These checks verify the complete project deliverables; broader production hardening notes are covered in the [project report](./progress-docs/project-report.md).

### X-Ray service map

This capture was taken right after running the built-in test command
(`python -m multi_agent_ecommerce_rag.agent_orchestrator test`). It shows the
client connected to `NovaMart-Orchestrator`, the worker agents, and the Knowledge Base nodes.

![X-Ray service map captured after the built-in test run](./screenshots/15-xray-service-map-after-built-in-test.png)

## Observed Metrics

These numbers come from the test runs, CloudWatch dashboard, and AWS Console captures in [screenshots/standout-suggestions-implemented/](./screenshots/standout-suggestions-implemented/README.md) and [progress-docs/project-report.md](./progress-docs/project-report.md).

| Area | Observed Result | Notes |
|---|---|---|
| **Test suite** | **120 / 120** across Tasks 2-6 (**40 / 40** on Task 2) | Covers agent setup, Guardrail v1, AgentCore Runtime (`READY`), Memory (`ACTIVE`, 7-day expiry), 3 KBs, and X-Ray/CloudWatch config |
| **Multi-agent RAG** | **5 agents** (Haiku 4.5 router, 4 Sonnet 4.5 workers) + **3 parallel KB retrievers** (`11.8s` fan-out on 1024-dim cosine S3 Vectors) | Routing runs at `temperature=0.0`; policy retrieval runs in parallel with `ThreadPoolExecutor` |
| **Per-agent latency (CloudWatch)** | `CommunicationAgent` **~7.5s**, `RefundAgent` **~8.8s**, `InventoryAgent` **~10.5s**, `PolicyAgent` **~17s** | Tracked via custom `NovaMart/Agents` metrics; `PolicyAgent` takes longest because of 3-KB retrieval plus synthesis |
| **DynamoDB session recall** | **36.9s -> 5.6s** on resumed session `mem-demo-1`; **12 items** (`META`, `AGENT`, 10 ordered `MSG` rows, **7-day TTL**) | `DynamoDbSessionStorage` keeps turn-by-turn history across restarts, alongside AgentCore Memory (`SESSION_SUMMARY`) |
| **Guardrails & governance** | **16-case** suite (**12/16 passed**, **4** edge-case findings, **0.84s** avg); **6-request** pipeline (**1.72s** avg, **3/3** adversarial blocks, **1** email anonymization, `KillSwitch` tripped after **3 violations in 60s**, **6** audit log entries); **3/3** live runtime blocks | Covers `RateLimiter`, `KillSwitch`, input/output `apply_guardrail`, `MetricsDashboard`, and `AuditLog` |

![NovaMart-MultiAgent-Observability CloudWatch dashboard](./screenshots/standout-suggestions-implemented/15-cloudwatch-dashboard-complete.png)

### Web UI (`app.py`)

I also added a local Streamlit frontend ([app.py](./app.py)) that calls the deployed AgentCore Runtime (`invoke_agent()`) and displays each response with its latency and X-Ray trace ID (`uv run --with streamlit streamlit run app.py`).

![NovaMart Streamlit customer support UI](./screenshots/standout-suggestions-implemented/16.2-streamlit-order-status.jpg)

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
# Live Bedrock Guardrail 16-case suite (requires AWS credentials + GUARDRAIL_ID/GUARDRAIL_VERSION in .env)
uv run --project . python -m multi_agent_ecommerce_rag.governance

# Live layered governance pipeline demo (rate limit -> kill switch -> input/output guardrails -> audit log)
uv run --project . python -m multi_agent_ecommerce_rag.governance pipeline
```

### Summary

- Layered controls: guardrails, kill switch, rate limiting, metrics, and an audit log.
- All 4 Bedrock Guardrail policy types: content, PII, topic, and word filtering.
- Split PII handling: credit cards and SSNs are blocked; email addresses and phone numbers are anonymized.
- Cooldown on the kill switch so it does not flap back and forth during a violation spike.
- Every pipeline decision is written to the audit log without storing raw PII.

## Infrastructure

The CloudFormation starter template currently creates:

- DynamoDB tables for customers, orders, and workflow state.
- An encrypted, versioned S3 bucket for policy documents.
- An S3 Vectors bucket with three policy vector indexes (Returns, Shipping, and Warranty).

It also defines the AgentCore execution role and a CloudWatch log group. The
runtime, Guardrail, Memory, and X-Ray settings are configured separately; see
the [template](./infrastructure/starter_stack.yaml) for the exact resources it
creates.

The [AgentCore project folder](./agentcore/README.md) holds the CLI
configuration and CDK scaffold. The runtime is deployed separately with the
AgentCore CLI, which stages the Python modules into `build/runtime/`.

## Getting Started (Clone & Run)

**Prerequisites:** Python 3.13+, [uv](https://docs.astral.sh/uv/), AWS CLI configured with credentials in `us-east-1`, Amazon Bedrock model access (Claude Haiku 4.5, Claude Sonnet 4.5, Titan Embed Text v2), and the [AgentCore CLI](https://github.com/aws/agentcore-cli) (`npm i -g @aws/agentcore`) for runtime deployment.

### 1. Clone and install dependencies

```powershell
git clone https://github.com/harveenkaur282-web/Multi-Agent-Ecommerce-RAG.git
cd Multi-Agent-Ecommerce-RAG
uv sync
```

### 2. Create your local environment file

```powershell
Copy-Item .env.example .env
```

`.env` is gitignored — keep all real resource IDs and ARNs there, never in `.env.example`.

### 3. Deploy the AWS foundation stack and seed sample data

```powershell
# Optional: lint the CloudFormation template first
uv run cfn-lint infrastructure/starter_stack.yaml

# Deploy DynamoDB tables, S3 policy bucket, S3 Vectors bucket/indexes, IAM role, and CloudWatch log group
aws cloudformation deploy `
  --template-file infrastructure/starter_stack.yaml `
  --stack-name udacity-agentcore `
  --region us-east-1 `
  --capabilities CAPABILITY_NAMED_IAM

# Seed customers, orders, and policy documents
uv run python infrastructure/seed_data.py
```

### 4. Create the three Knowledge Bases

In the AWS Console (`us-east-1`), open the **Amazon Bedrock AgentCore** section and go to **Knowledge Bases**. In current console versions this is where Knowledge Bases are listed; the older **Bedrock → Knowledge Bases** menu no longer shows them. Create three Knowledge Bases using `amazon.titan-embed-text-v2:0` and the S3 Vectors indexes provisioned by the stack:
- **Returns** (`policies/returns/` → `returns-policy-index`)
- **Shipping** (`policies/shipping/` → `shipping-policy-index`)
- **Warranty** (`policies/warranty/` → `warranty-policy-index`)

Sync all three data sources and paste their IDs into `RETURNS_KB_ID`, `SHIPPING_KB_ID`, and `WARRANTY_KB_ID` in `.env`.

### 5. (Optional) Create the `agent-sessions` table for persistent chat memory

```powershell
aws dynamodb create-table `
  --table-name agent-sessions `
  --attribute-definitions AttributeName=pk,AttributeType=S AttributeName=sk,AttributeType=S `
  --key-schema AttributeName=pk,KeyType=HASH AttributeName=sk,KeyType=RANGE `
  --billing-mode PAY_PER_REQUEST `
  --region us-east-1

aws dynamodb update-time-to-live `
  --table-name agent-sessions `
  --time-to-live-specification "Enabled=true,AttributeName=ttl" `
  --region us-east-1
```

### 6. Deploy the Guardrail, AgentCore Runtime, Memory, and Observability

```powershell
uv run --project . python -m multi_agent_ecommerce_rag.agent_orchestrator deploy
```

Copy the printed `AGENTCORE_RUNTIME_ARN`, `GUARDRAIL_ID`, and `GUARDRAIL_VERSION` values into `.env`.

### 7. Run, test, and explore

```powershell
# Automated validation (task2 runs offline; all verifies live AWS resources)
uv run python tests/test_agent.py task2
uv run python tests/test_agent.py all

# Built-in 3 scenarios (refund, policy, arithmetic)
uv run --project . python -m multi_agent_ecommerce_rag.agent_orchestrator test

# Interactive terminal chat (supports resuming a Session ID via DynamoDB agent-sessions)
uv run --project . python -m multi_agent_ecommerce_rag.agent_orchestrator chat

# Call the deployed AgentCore Runtime directly
uv run --project . python -m multi_agent_ecommerce_rag.agent_orchestrator invoke "What is my order status?" CUST-001

# Layered governance checks (16-case suite & full RateLimiter/KillSwitch pipeline demo)
uv run --project . python -m multi_agent_ecommerce_rag.governance
uv run --project . python -m multi_agent_ecommerce_rag.governance pipeline

# Launch the Streamlit web chat UI
uv run --with streamlit streamlit run app.py
```

### 8. Cleanup (Tear Down All AWS Resources)

To remove every AWS resource created by this project in dependency order (Knowledge Bases, AgentCore Runtime and Memory, Bedrock Guardrail, S3 buckets and object versions, S3 Vectors, CloudFormation stack, IAM roles, CloudWatch log groups, and X-Ray Transaction Search):

```powershell
# Preview what will be deleted (dry run)
uv run python infrastructure/cleanup.py

# Delete all core project resources and disable CloudWatch Transaction Search
uv run python infrastructure/cleanup.py --yes --disable-transaction-search

# Delete the optional DynamoDB session table and CloudWatch dashboard if created
aws dynamodb delete-table --table-name agent-sessions --region us-east-1
aws cloudwatch delete-dashboards --dashboard-names NovaMart-MultiAgent-Observability --region us-east-1

# Re-run dry run to confirm nothing remains
uv run python infrastructure/cleanup.py
```

After cleanup completes, clear the resource IDs in your local `.env`.

## Project Layout

| Path | Purpose |
|---|---|
| `infrastructure/` | CloudFormation infrastructure |
| `agentcore/` | AgentCore CLI configuration and CDK deployment scaffold |
| `diagrams/` | Architecture and request-flow diagrams |
| `src/multi_agent_ecommerce_rag/` | Packaged Python implementation of the agents, tools, and runtime entry point |
| `src/multi_agent_ecommerce_rag/governance.py` | Layered Bedrock Guardrail governance pipeline, rate limiter, kill switch, metrics, and audit log |
| `src/multi_agent_ecommerce_rag/session_storage.py` | DynamoDB-backed Strands `SessionRepository` (`agent-sessions` table) |
| `app.py` | Local Streamlit customer-support chat UI wired to the deployed AgentCore Runtime |
| `smoke_tests/` | Manual smoke-test scripts for Refund Agent and Guardrail checks |
| `tests/` | Project and AWS-backed validation checks |
| `progress-docs/` | Project report and deployment evidence |
| `agents&tools_reference.md` | Agent graph and role reference |
| `udacity_aws_certificate.pdf` | Verified Udacity Future AWS Agent Engineer Nanodegree certificate |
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

## Certificate

Completed as part of the **Udacity Future AWS Agent Engineer** Nanodegree program:

- [Verified Nanodegree Certificate (PDF)](./udacity_aws_certificate.pdf)
- [Verify on Udacity](https://www.udacity.com/certificate/e/bc33a62e-900d-11f1-b9a1-8f9b94741621)
