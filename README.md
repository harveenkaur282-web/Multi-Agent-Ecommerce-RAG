# Multi-Agent E-commerce RAG

An AWS-based reference project for a multi-agent customer-support system. The design uses an orchestrator, specialist agents, shared DynamoDB workflow state, and parallel policy retrieval.

> **Project status (latest recorded validation: 2026-11-28):** The five-agent Python implementation and AgentCore Runtime deployment are in place. The latest recorded all-task check reports 120/120 across Tasks 2–6, and the runtime was reported `READY`; this is evidence of configured resources and tested scenarios, not production readiness. Broader end-to-end routing reliability, retrieval quality, and sustained observability still need evaluation. See the [project report](./progress-docs/project-report.md) for evidence and limitations.

## Implementation

This section links the main project components to their source, checks, and
supporting evidence. Source files use the package paths listed in
[Source paths used by this repository](#source-paths-used-by-this-repository).

| Area | Implementation | Checks and evidence |
|---|---|---|
| Multi-agent system | [Agent builders, tools, routing, and WorkflowState](./src/multi_agent_ecommerce_rag/agent_orchestrator.py); model IDs in [config.py](./config.py) | Run `uv run python tests/test_agent.py task2`. The latest local run passed 40/40. The test checks construction, tool counts, models, and the parallel-retrieval pattern; it does not prove every live routing sequence. See the Task 2 section in the [project report](./progress-docs/project-report.md). |
| Runtime and Guardrails | `create_guardrail()`, `_apply_guardrail()`, and `deploy_to_agentcore_runtime()` in [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py); CLI wrapper in [agentcore_cli.py](./src/multi_agent_ecommerce_rag/agentcore_cli.py) | Run `uv run python tests/test_agent.py task3` with AWS access. See the [runtime deployment](./screenshots/04-runtime-deployment-complete.png), [Guardrail status](./screenshots/06-guardrail-ready.png), [allowed math request](./screenshots/09-math-guardrail-allowed.png), and [deployment report](./progress-docs/project-report.md). |
| Memory and Knowledge Bases | `configure_memory()` and `build_policy_agent()` in [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py); retrieval helper in [bedrock_kb_retrieval.py](./src/multi_agent_ecommerce_rag/bedrock_kb_retrieval.py) | Run `uv run python tests/test_agent.py task4` and `task5` with AWS access. See [Memory active](./screenshots/05-runtime-memory-active.png), [Knowledge Bases available](./screenshots/03-knowledge-bases-available.png), [KB validation output](./progress-docs/images/validation-knowledge-bases.png), and [KB setup/report](./progress-docs/project-report.md). |
| Observability | `configure_observability()` in [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py) and tracing helpers in [agent_observability.py](./src/multi_agent_ecommerce_rag/agent_observability.py) | Run `uv run python tests/test_agent.py task6` with AWS access. The [X-Ray service map captured after the built-in test run](./screenshots/15-xray-service-map-after-built-in-test.png) shows the connected nodes; the [observability validation capture](./progress-docs/images/validation-observability.png) and [trace report](./progress-docs/project-report.md) provide additional evidence. |
| Code structure | Agent builders and `@tool` docstrings in [agent_orchestrator.py](./src/multi_agent_ecommerce_rag/agent_orchestrator.py); module path mapping below | The builders, configured model constants, and tool documentation are in source. The path table explains the package layout used by this repository. |

### Validation

Run the local Task 2 checks from the repository root:

```powershell
uv run python tests/test_agent.py task2
```

Tasks 3–6 query live AWS/Bedrock resources; they require AWS credentials,
configured resources, and populated local settings. Task 5 performs Knowledge
Base retrieval, and the built-in `test` scenario can update order data. Review
AWS identity, costs, and data effects before running those checks. `all` runs
the AWS-backed suites as well.

The latest recorded all-task run passed **120/120** on 2026-11-28; see the
[score capture](./progress-docs/images/validation-score-120.png). Task 2 was
also rerun locally and passed **40/40**. These results validate the checks
listed in the report, not production readiness, retrieval answer quality, or
guaranteed Orchestrator tool ordering.

**Routing note:** the system prompt specifies initialization first and
CommunicationAgent last. State checks also reject missing WorkflowState and
missing inventory findings for refunds, but there is no complete state machine
that mechanically guarantees the first/last tool-call order for every request.
See the routing implementation and trace findings in the
[project report](./progress-docs/project-report.md).

## Agent Architecture

The diagram shows the implemented agent roles and how work and shared state are intended to flow through the system.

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

The diagram describes the architecture; it does not guarantee tool-call ordering or prove every request path. The current routing-order limitations and validation evidence are documented in the project report.

## Example Request Flow

This sequence diagram follows a sample return request through the orchestrator and specialist agents, including shared Workflow State reads and writes.

![Sequence diagram for a return request across the multi-agent workflow](./diagrams/request-flow-scenarios.png)

## Workflow State Progression

This conceptual diagram illustrates how agent results accumulate in the shared Workflow State item and how successful writes increment its version. The stage labels are explanatory, not persisted status values; not every request populates every agent field.

![Conceptual Workflow State progression and version increments](./diagrams/workflow-state-progression.png)

## Infrastructure

The current CloudFormation template defines:

- DynamoDB tables for customers, orders, and workflow state.
- An encrypted, versioned S3 bucket for policy documents.
- An S3 Vectors bucket and a Returns policy vector index.

The template also defines the AgentCore execution role and a CloudWatch log group, but not the AgentCore runtime, Guardrails, or X-Ray infrastructure. See the [CloudFormation template](./infrastructure/starter_stack.yaml) for its exact current resources.

The [AgentCore project folder](./agentcore/README.md) contains the CLI configuration and CDK deployment scaffold. The runtime is deployed separately through the AgentCore CLI; it is not created by `starter_stack.yaml`. The CLI helper stages the packaged Python modules into `build/runtime/` before deployment.

## Getting Started

This repository uses [uv](https://docs.astral.sh/uv/) for Python dependencies and environments.

```powershell
uv sync
```

Copy the example environment file and fill in the Knowledge Base IDs after creating the Knowledge Bases:

```powershell
Copy-Item .env.example .env
```

`.env` is ignored by Git; keep real IDs and credentials there, not in `.env.example`.

The root-level `config.py` exposes these values through `get_settings()`. Blank
Knowledge Base IDs are returned as `None`.

The installed project console script is still a greeting-only placeholder; it does not launch the agent graph:

```powershell
uv run multi-agent-ecommerce-rag
```

To run the implemented Orchestrator, use its Python module entry point from the repository root. These commands require the configured `.env`, AWS credentials, and the relevant AWS resources:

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

Validate the CloudFormation template:

```powershell
uv run cfn-lint infrastructure/starter_stack.yaml
```

Run the local orchestration checks:

```powershell
uv run python tests/test_agent.py task2
```

Tasks 3–6 in `tests/test_agent.py` query live AWS resources; they require AWS credentials and configured resources. The `all` selector runs those AWS-backed checks as well.

To deploy or update the AWS stack, configure AWS CLI credentials and select the intended account and region first:

```powershell
aws cloudformation deploy `
  --template-file infrastructure/starter_stack.yaml `
  --stack-name udacity-agentcore `
  --region us-east-1 `
  --capabilities CAPABILITY_NAMED_IAM
```

Dependency declarations live in `pyproject.toml`; `uv.lock` records the resolved environment. After changing dependencies, run `uv lock` and `uv sync`.

## Project Layout

| Path | Purpose |
|---|---|
| `infrastructure/` | CloudFormation infrastructure |
| `agentcore/` | AgentCore CLI configuration and CDK deployment scaffold |
| `diagrams/` | Architecture and request-flow diagrams |
| `src/multi_agent_ecommerce_rag/` | Packaged Python implementation of the agents, tools, and runtime entry point |
| `tests/` | Unit tests |
| `progress-docs/` | Canonical project report and deployment evidence |
| `agents&tools_reference.md` | Agent graph and role reference |
| `pyproject.toml`, `uv.lock` | Project metadata and uv dependency lock |

### Source paths used by this repository

The starter materials use a flat `src/` layout. This repository places those
modules inside the `multi_agent_ecommerce_rag` package. The path difference is
organizational: the corresponding implementation is at the package path below,
rather than in a separate flat copy.

| Rubric/reference path | Repository path |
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
