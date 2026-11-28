# Multi-Agent E-commerce RAG

An AWS-based reference project for a multi-agent customer-support system. The design uses an orchestrator, specialist agents, shared DynamoDB workflow state, and parallel policy retrieval.

> **Project status:** The architecture and CloudFormation infrastructure are being developed. An AgentCore CLI/CDK scaffold is present, but its runtime entry point is not implemented or deployed. The Python package, agents, and tools remain a scaffold.

## Agent Architecture

The diagram shows the intended agent graph and how work and shared state flow through the system.

![Agent architecture graph](./diagrams/agent-architecture.png)

The orchestrator routes customer requests to specialist agents:

| Component | Intended responsibility |
|---|---|
| Orchestrator | Classify and route requests; coordinate shared workflow state |
| Inventory agent | Retrieve customer and order information |
| Policy agent | Coordinate parallel retrieval from Returns, Shipping, and Warranty knowledge bases |
| Refund agent | Evaluate return/refund eligibility |
| Communication agent | Compose the final customer-facing response |
| Workflow State table | Persist session state shared across agents |

The graph is a design reference, not a claim that the agents or runtime are already operational.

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

The [AgentCore project folder](./agentcore/README.md) contains the CLI configuration and CDK deployment scaffold. It has no deployment target configured and is not ready to deploy until the runtime code exists.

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

Run the current package scaffold:

```powershell
uv run multi-agent-ecommerce-rag
```

At present, the command prints a scaffold greeting; it does not run the agent graph.

Validate the CloudFormation template:

```powershell
uv run cfn-lint infrastructure/starter_stack.yaml
```

Run the unit tests:

```powershell
uv run python -m unittest discover -s tests
```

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
| `agentcore/` | AgentCore CLI configuration and CDK scaffold; runtime not yet deployed |
| `diagrams/` | Architecture and request-flow diagrams |
| `src/multi_agent_ecommerce_rag/` | Python package scaffold |
| `tests/` | Unit tests |
| `progress-docs/` | Canonical project report and deployment evidence |
| `agents&tools_reference.md` | Agent graph and role reference |
| `pyproject.toml`, `uv.lock` | Project metadata and uv dependency lock |

## Project Report

- [Complete project report](./progress-docs/project-report.md)

## Related References

- [Agent architecture and roles](./agents%26tools_reference.md)
- [Consolidated theory and interview preparation](./progress-docs/project-report.md)
