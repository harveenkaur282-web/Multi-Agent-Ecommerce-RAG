# NovaMart Project Screenshots

This folder holds the curated deliverable screenshots for the project.

> **Key highlights:**
> 1. [Tasks 2–6 validation — 120/120](./02-tasks-passed-120-of-120.png)
> 2. [3 Bedrock Knowledge Bases (`Available`)](./03-knowledge-bases-available.png)
> 3. [AgentCore Runtime (`READY`)](./04-runtime-deployment-complete.png) & [AgentCore Memory (`ACTIVE`)](./05-runtime-memory-active.png)
> 4. [Bedrock Guardrail (`Ready`, v1)](./06-guardrail-ready.png)
> 5. [X-Ray Service Map (captured after the built-in `test` run; connected agent + KB graph)](./15-xray-service-map-after-built-in-test.png)
> 6. [Standout extensions showcase](./standout-suggestions-implemented/README.md) (Adversarial Guardrails, DynamoDB Session Memory, CloudWatch Dashboard, Streamlit UI)

The detailed step-by-step captures follow below; full context and code walkthroughs live in [progress-docs/project-report.md](../progress-docs/project-report.md).

## Deliverable evidence

### Foundation infrastructure

This capture records the initial `udacity-agentcore` CloudFormation deployment reaching `CREATE_COMPLETE` during the first customer-table milestone. The stack was expanded in later updates; this image does not by itself show the final resource set.

![Initial foundation stack deployment reached CREATE_COMPLETE](./01-foundation-stack-create-complete.png)

### Implementation and validation

The recorded Tasks 2–6 run passed with 120/120. This validates the checks represented by that run, not production readiness.

![Tasks 2–6 passed with 120/120](./02-tasks-passed-120-of-120.png)

### Knowledge Bases and runtime

The console lists the Returns, Shipping, and Warranty Knowledge Bases as `Available`. The deployment capture shows the runtime deployment; the terminal output also shows the runtime reaching `READY` and Memory becoming `ACTIVE`.

![Returns, Shipping, and Warranty Knowledge Bases available](./03-knowledge-bases-available.png)

### Environment configuration

The local `.env` has the three Knowledge Base IDs, Runtime ARN, and Guardrail settings populated. It is not copied into this showcase because it contains account- and resource-specific configuration.

### Runtime deployment

![Runtime deployment completed](./04-runtime-deployment-complete.png)

![Runtime ready and AgentCore Memory active](./05-runtime-memory-active.png)

### Guardrail and live requests

The Guardrail is `Ready`.

![Bedrock Guardrail ready](./06-guardrail-ready.png)

### Single demo request: refund case

These five ordered captures document one local demo run from the customer request through inventory lookup, refund eligibility and initiation, the Workflow State summary, and the final customer-facing response.

![Demo request begins and InventoryAgent retrieves order and customer facts](./07.1-single-demo-refund-start-and-inventory.png)

![RefundAgent checks eligibility and initiates the return](./07.2-single-demo-refund-eligibility.png)

![Refund result is handed off to CommunicationAgent](./07.3-single-demo-refund-communication-handoff.png)

![Workflow State summary shows Inventory, Refund, and Communication populated](./07.4-single-demo-refund-workflow-state.png)

![Final refund response and successful X-Ray trace publication](./07.5-single-demo-refund-final-response.png)

### Three built-in test scenarios

These 20 ordered captures show the built-in refund, policy, and arithmetic scenarios. In this repeat run, order `ORD-27176` was already marked `return_initiated`, so the RefundAgent reports the existing return rather than initiating another one.

#### Scenario 1: refund request

![Built-in test starts the refund scenario and InventoryAgent lookup](./08.01-built-in-refund-run-start.png)

![Refund scenario finds an existing return and begins RefundAgent evaluation](./08.02-built-in-refund-existing-return.png)

![RefundAgent recognizes the prior return and hands off to CommunicationAgent](./08.03-built-in-refund-handoff.png)

![CommunicationAgent response for the refund scenario](./08.04-built-in-refund-response-1.png)

![Refund response continuation and transition to the policy scenario](./08.05-built-in-refund-response-2.png)

#### Scenario 2: policy question

![Policy scenario starts after the refund scenario trace](./08.06-built-in-policy-run-start.png)

![PolicyAgent launches parallel retrieval from all three Knowledge Bases](./08.07-built-in-policy-parallel-retrieval.png)

![Policy retrieval output segment 1](./08.08-built-in-policy-results-1.png)

![Policy retrieval output segment 2](./08.09-built-in-policy-results-2.png)

![Policy retrieval output segment 3](./08.10-built-in-policy-results-3.png)

![Policy retrieval output segment 4](./08.11-built-in-policy-results-4.png)

![Policy evidence is synthesized into a Premium return-policy answer](./08.12-built-in-policy-synthesis.png)

![Policy response explains the Premium return process](./08.13-built-in-policy-response-1.png)

![CommunicationAgent reads Workflow State and continues the policy response](./08.14-built-in-policy-response-2.png)

![Policy response continuation](./08.15-built-in-policy-response-3.png)

![Policy response completion and Workflow State update](./08.16-built-in-policy-response-4.png)

![Policy trace closes and the arithmetic scenario begins](./08.17-built-in-policy-end-arithmetic-start.png)

#### Scenario 3: arithmetic question

![Arithmetic request is routed directly to CommunicationAgent](./08.18-built-in-arithmetic-calculation.png)

![Arithmetic response calculates the discounted total](./08.19-built-in-arithmetic-response.png)

![Arithmetic response completes and publishes its X-Ray trace](./08.20-built-in-arithmetic-trace.png)

### Additional live requests

The deployed runtime allowed this arithmetic request and returned the discounted total of `$134.96`.

![Deployed runtime math invocation allowed by the Guardrail](./09-math-guardrail-allowed.png)

The following captures show separate order-status, refund-eligibility, and shipping-policy invocations.

![Order-status invocation](./10-order-status-invocation.png)

![Refund-eligibility invocation](./11-refund-eligibility-invocation.png)

![Shipping-policy invocation](./12-shipping-policy-invocation.png)

### X-Ray observability

The service map was captured after redeployment and three CLI invocations and shows the connected agent and Knowledge Base nodes. The node list displays aggregate latency and fault metrics; it does not replace request-specific trace details.

![X-Ray service map](./13-xray-service-map.png)

![X-Ray node latency and fault metrics](./14-xray-node-metrics.png)

This separate service-map capture was taken after running the built-in test command and shows the client connected through the Orchestrator to the worker agents and Knowledge Base nodes.

![X-Ray service map captured after the built-in test run](./15-xray-service-map-after-built-in-test.png)

### Standout suggestions implemented: adversarial guardrail validation & layered governance

See [standout-suggestions-implemented/README.md](./standout-suggestions-implemented/README.md) for full details. These captures document the 16-case Bedrock Guardrail suite, the layered governance pipeline demo (`RateLimiter`, `KillSwitch`, `AuditLog`, `MetricsDashboard`), and three live adversarial invocations blocked by the deployed AgentCore Runtime.

![16-case Bedrock Guardrail suite](./standout-suggestions-implemented/01-governance-16-cases.jpg)

![Layered governance pipeline demo](./standout-suggestions-implemented/02-governance-pipeline-demo.jpg)

![Deployed runtime blocking competitor mention](./standout-suggestions-implemented/03-runtime-blocked-competitor.png)

![Deployed runtime blocking legal threat](./standout-suggestions-implemented/04-runtime-blocked-legal-threat.png)

![Deployed runtime blocking prompt injection](./standout-suggestions-implemented/05-runtime-blocked-prompt-injection.png)

#### Persistent conversation memory: DynamoDB `agent-sessions` table

![AWS CLI create-table for agent-sessions](./standout-suggestions-implemented/06-agent-sessions-create-cli-1.png)

![Table ARN and wait table-exists completion for agent-sessions](./standout-suggestions-implemented/07-agent-sessions-create-cli-2.jpg)

![DynamoDB Console showing agent-sessions Active](./standout-suggestions-implemented/08-agent-sessions-console-active.png)

![AWS CLI enabling TTL on agent-sessions](./standout-suggestions-implemented/09-agent-sessions-ttl-cli.png)

![AWS CLI describe-table confirming ACTIVE status](./standout-suggestions-implemented/10-agent-sessions-describe-cli.jpg)

![DynamoDB Console confirming TTL On for agent-sessions](./standout-suggestions-implemented/11-agent-sessions-ttl-console.png)

#### Persistent conversation memory: cross-restart recall & DynamoDB items

These captures show Session 1 (`mem-demo-1`) querying `ORD-27176`, exiting, restarting a new process with the same Session ID `mem-demo-1`, recalling `ORD-27176` in `5.6s`, and the 12 persisted items (`META`, `AGENT#OrchestratorAgent`, and 10 ordered `MSG` records with TTL) in DynamoDB `agent-sessions`.

![Session 1 start with mem-demo-1](./standout-suggestions-implemented/12.1-chat-session1-start.jpg)

![Session 1 DynamoDB memory attached and Inventory lookup](./standout-suggestions-implemented/12.2-chat-session1-memory-attached-and-inventory.jpg)

![Session 1 CommunicationAgent handoff](./standout-suggestions-implemented/12.3-chat-session1-communication-handoff.jpg)

![Session 1 Workflow State summary](./standout-suggestions-implemented/12.4-chat-session1-workflow-state.jpg)

![Session 1 final response](./standout-suggestions-implemented/12.5-chat-session1-response.jpg)

![Session 1 quit and Session 2 resume with mem-demo-1](./standout-suggestions-implemented/12.6-chat-session1-quit-and-session2-resume.jpg)

![Session 2 recall query](./standout-suggestions-implemented/12.7-chat-session2-recall-query.jpg)

![Session 2 recall response part 1](./standout-suggestions-implemented/12.8-chat-session2-recall-response-1.jpg)

![Session 2 recall response part 2 and X-Ray trace](./standout-suggestions-implemented/12.9-chat-session2-recall-response-2-and-trace.jpg)

![DynamoDB agent-sessions Explore items showing 12 persisted rows](./standout-suggestions-implemented/13-agent-sessions-explore-items.jpg)

#### CloudWatch observability dashboard (`NovaMart-MultiAgent-Observability`)

![Creating NovaMart-MultiAgent-Observability dashboard](./standout-suggestions-implemented/14.1-cloudwatch-dashboard-create.png)

![Adding Metrics widgets to the CloudWatch dashboard](./standout-suggestions-implemented/14.2-cloudwatch-dashboard-add-widget.png)

![Completed NovaMart-MultiAgent-Observability CloudWatch dashboard](./standout-suggestions-implemented/15-cloudwatch-dashboard-complete.png)

#### Streamlit web chat UI (`app.py`)

![Streamlit UI routing request](./standout-suggestions-implemented/16.1-streamlit-routing.jpg)

![Streamlit UI Order Status response](./standout-suggestions-implemented/16.2-streamlit-order-status.jpg)

![Streamlit UI Premium Return Policy part 1](./standout-suggestions-implemented/16.3-streamlit-premium-policy-1.jpg)

![Streamlit UI Premium Return Policy part 2](./standout-suggestions-implemented/16.4-streamlit-premium-policy-2.jpg)

![Streamlit UI Discount Calculation response](./standout-suggestions-implemented/16.5-streamlit-discount-calculation.jpg)
