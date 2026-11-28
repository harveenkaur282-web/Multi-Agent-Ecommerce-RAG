# Amazon Bedrock AgentCore

This directory contains the AgentCore CLI project configuration and its CDK
deployment scaffold. The AgentCore Runtime is deployed separately from the
CloudFormation foundation stack using the CLI; the latest deployment evidence
and current limitations are recorded in the [project report](../progress-docs/project-report.md).

## Files and directories

- `agentcore.json` declares the runtime entry point, runtime version, code
  location, and other AgentCore resources.
- `aws-targets.json` lists the configured AWS account/Region deployment target.
- `.llm-context/` contains read-only schema references for the two JSON
  configuration files.
- `cdk/` contains the TypeScript CDK application used by the AgentCore CLI.
- `.gitignore` excludes local credentials, CLI state, and generated build
  artifacts.

The configured runtime uses `agent_orchestrator.py` from `build/runtime/` and
targets Python 3.12. The `agentcore_cli.py` helper stages this runtime package
from the modules in `src/multi_agent_ecommerce_rag/`, together with the
repository-level `config.py`, before the CLI deploys it. The main repository's
local Python environment may use a different Python version.

## Validate the CDK scaffold

From this directory:

```powershell
cd cdk
npm ci
npm run build
npm test
```

To intentionally deploy or update the runtime, run the project command from
the repository root:

```powershell
uv run --project . python -m multi_agent_ecommerce_rag.agent_orchestrator deploy
```

This command contacts AWS and may update the deployed runtime. Confirm the AWS
account, Region, environment configuration, and intended changes before running
it. The `infrastructure/starter_stack.yaml` remains the source for the
foundation DynamoDB, S3, IAM, and CloudWatch resources.

Shared Python agent logic lives in `src/multi_agent_ecommerce_rag/`; the
rubric's flat `src/*.py` paths refer to these packaged modules.
