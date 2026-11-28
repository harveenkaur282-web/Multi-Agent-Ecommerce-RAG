# NovaMart Project Screenshots

This folder is a curated showcase of the main project deliverables. It contains presentation copies; the project report has the detailed implementation history and additional evidence.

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

The Guardrail is `Ready`. The CLI captures show representative order-status, refund-eligibility, and shipping-policy responses.

![Bedrock Guardrail ready](./06-guardrail-ready.png)

![Order-status invocation](./07-order-status-invocation.png)

![Refund-eligibility invocation](./08-refund-eligibility-invocation.png)

![Shipping-policy invocation](./09-shipping-policy-invocation.png)

### X-Ray observability

The service map was captured after redeployment and three CLI invocations and shows the connected agent and Knowledge Base nodes. The node list displays aggregate latency and fault metrics; it does not replace request-specific trace details.

![X-Ray service map](./10-xray-service-map.png)

![X-Ray node latency and fault metrics](./11-xray-node-metrics.png)
