"""
agent_orchestrator.py
=====================
Enterprise Multi-Agent Customer Support System
Built with Strands Agents SDK + Amazon Bedrock AgentCore

Architecture implemented:

  Customer Request
        │
  OrchestratorAgent  (Claude Haiku 4.5 - fast routing, manages WorkflowState)
        │
   ┌────┼────────────────────┬────────────────────────┐
   │    │                    │                        │
InventoryAgent   PolicyAgent   RefundAgent  CommunicationAgent
(DynamoDB)    (Multi-Agent RAG)  (DynamoDB)   (composes response)
                    │
         ┌──────────┼──────────┐
    ReturnsPolicyRetriever  ShippingPolicyRetriever  WarrantyPolicyRetriever
        (KB: returns)           (KB: shipping)           (KB: warranty)
         └──────────── all run in PARALLEL ────────────┘

Shared state flows through DynamoDB WorkflowStateTable.
OrchestratorAgent creates state at start, each routing tool reads and
updates it after the worker responds.

Commands:
  uv run --project <repo-root> python -m multi_agent_ecommerce_rag.agent_orchestrator test
  uv run --project <repo-root> python -m multi_agent_ecommerce_rag.agent_orchestrator chat
  uv run --project <repo-root> python -m multi_agent_ecommerce_rag.agent_orchestrator deploy
  uv run --project <repo-root> python -m multi_agent_ecommerce_rag.agent_orchestrator invoke "<msg>"
  uv run --project <repo-root> python -m multi_agent_ecommerce_rag.agent_orchestrator serve

Deployment uses the AgentCore CLI (`agentcore`, npm package @aws/agentcore,
https://github.com/aws/agentcore-cli) through the pre-written helper
agentcore_cli.py - see the README for the prerequisites (Node.js 20+, uv).
"""

import boto3
import json
import time
import os
import sys
import uuid
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional
from datetime import date 

# Resolve local imports from this file's location, not the current directory.
# Run through uv so third-party dependencies come from this project's environment.
_PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.dirname(os.path.dirname(_PACKAGE_DIR))
for _import_path in (_PROJECT_ROOT, _PACKAGE_DIR):
    if _import_path not in sys.path:
        sys.path.insert(0, _import_path)

# Strands Agents SDK - see: https://github.com/strands-agents/sdk-python
from botocore import model
from strands import Agent
from strands.models import BedrockModel
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

import config
from bedrock_kb_retrieval import retrieve_from_knowledge_base, format_kb_results

# Configure logging for debugging
logging.basicConfig(
    level=logging.WARNING,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────
# OUTPUT UTILITIES
# ─────────────────────────────────────────────────────
# Terminal trace UI, ANSI colour constants, and agent metadata
# are defined in agent_utils.py - keeping this file focused on
# agent architecture.
from agent_utils import (
    _C, _trace_print, _trace_writer, _real_stdout, _TraceWriter,
    _strip_xml_tags, AgentTrace, _AGENT_META,
)

# ─────────────────────────────────────────────────────
# OBSERVABILITY
# ─────────────────────────────────────────────────────
# `tool` is the Strands @tool decorator wrapped so that every tool call is
# recorded as an X-Ray subsegment (the orchestrator's route_to_* tools become
# the worker-agent nodes on the X-Ray Service Map) and logged at INFO level.
# Use it exactly like `strands.tool`:  @tool  above each tool function.
from agent_observability import (
    tool, tracer, setup_logging, flush_logs, print_trace_hint,
    apply_observability_config, wait_for_runtime_ready,
)


# ─────────────────────────────────────────────────────
# AWS CLIENTS
# ─────────────────────────────────────────────────────
bedrock_agent_client = boto3.client('bedrock-agent', region_name=config.AWS_REGION)
bedrock_runtime      = boto3.client('bedrock-runtime', region_name=config.AWS_REGION)
agentcore_client     = boto3.client('bedrock-agentcore', region_name=config.AWS_REGION)
agentcore_control    = boto3.client('bedrock-agentcore-control', region_name=config.AWS_REGION)
dynamodb             = boto3.resource('dynamodb', region_name=config.AWS_REGION)
logs_client          = boto3.client('logs', region_name=config.AWS_REGION)


# ═══════════════════════════════════════════════════════
#  WORKFLOW STATE - SHARED DynamoDB STATE OBJECT
#
#  WorkflowState stores the accumulated context for one customer session:
#    - What the InventoryAgent found (order status, eligibility, customer tier)
#    - What the PolicyAgent found (relevant policy text)
#    - What the RefundAgent decided (approval/denial, reference number)
#    - The CommunicationAgent's final draft
#
#  The `version` field enables optimistic locking: every write is a
#  conditional DynamoDB update that fails if someone else updated first.
#  If the condition fails, the update is retried after a fresh read.
# ═══════════════════════════════════════════════════════

def _create_workflow_state(session_id: str, customer_id: str) -> dict:
    """
    Create a blank WorkflowState record at the start of a new customer session.

    Columns written on creation:
      session_id   - partition key
      customer_id  - who this session belongs to
      created_at   - ISO-8601 UTC timestamp (human-readable)
      version      - optimistic-locking counter (starts at 0)
      ttl          - Unix epoch for DynamoDB auto-expiry after 24 h

    The four agent columns (inventory_agent, policy_agent,
    refund_agent, communication_agent) are absent until each agent
    runs and writes its result - this keeps the initial row clean.
    """
    state = {
        'session_id':  session_id,
        'customer_id': customer_id,
        'created_at':  time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'version':     0,
        'ttl':         int(time.time()) + (24 * 3600),
    }
    table = dynamodb.Table(config.WORKFLOW_STATE_TABLE)
    table.put_item(
        Item=state,
        ConditionExpression='attribute_not_exists(session_id)'
    )
    return state


def _read_workflow_state(session_id: str) -> Optional[dict]:
    """
    Read the current WorkflowState for a session.
    """
    table = dynamodb.Table(config.WORKFLOW_STATE_TABLE)
    response = table.get_item(Key={'session_id': session_id})
    return response.get('Item')


# Trace singleton - created after _read_workflow_state so AgentTrace.summary()
# can read DynamoDB WorkflowState. The read_state_fn avoids a circular import.
trace = AgentTrace(read_state_fn=_read_workflow_state)


def _update_workflow_state(session_id: str, updates: dict,
                           expected_version: int, max_retries: int = 3) -> dict:
    """
    Update WorkflowState with optimistic locking.
    """
    from boto3.dynamodb.conditions import Attr

    table = dynamodb.Table(config.WORKFLOW_STATE_TABLE)

    for attempt in range(max_retries):
        try:
            update_expr_parts = [f"{k} = :{k}" for k in updates]
            update_expr_parts.append("version = :new_version")
            update_expr = "SET " + ", ".join(update_expr_parts)

            expr_values = {f":{k}": v for k, v in updates.items()}
            expr_values[':new_version']      = expected_version + 1
            expr_values[':expected_version'] = expected_version

            table.update_item(
                Key={'session_id': session_id},
                UpdateExpression=update_expr,
                ConditionExpression='version = :expected_version',
                ExpressionAttributeValues=expr_values
            )
            return _read_workflow_state(session_id)

        except dynamodb.meta.client.exceptions.ConditionalCheckFailedException:
            if attempt == max_retries - 1:
                raise RuntimeError(
                    f"WorkflowState update failed after {max_retries} retries "
                    f"(session: {session_id}). Too many concurrent writes."
                )
            logger.warning(
                f"WorkflowState version conflict on attempt {attempt+1}, retrying..."
            )
            current = _read_workflow_state(session_id)
            if current:
                expected_version = int(current['version'])
            time.sleep(0.1 * (attempt + 1))

    raise RuntimeError("WorkflowState update: unexpected exit from retry loop")


# ═══════════════════════════════════════════════════════
#  TASK 2 - MULTI-AGENT ORCHESTRATION
# ═══════════════════════════════════════════════════════


# ───────────────────────────────────────────────────────
#  2.A - INVENTORY AGENT
# ───────────────────────────────────────────────────────

def build_inventory_agent() -> Agent:
    """
    Build the Inventory Agent.

    Gathers order and customer facts from DynamoDB. Does NOT make decisions -
    only retrieves data for the OrchestratorAgent to share with downstream agents.
    """

    model = BedrockModel(model_id=config.WORKER_MODEL_ID, region_name=config.AWS_REGION, temperature=0.1)

    system_prompt = """You are NovaMart's Inventory Agent.
    Use your tools to retrieve factual order and customer information.
    Never invent order records, customer details, dates, or statuses.
    You do not approve or deny refunds and you do not decide return eligibility.
    Return the retrieved facts clearly.
    - For an order, identify its order ID and use the customer ID supplied in the request.
    - For a return or refund request, report the order status, product, order date and
      price, and also look up and report the customer's tier.
    - For account questions such as the customer's tier, use the customer tier tool.
    - For order history, list the customer's orders.
    - If information is missing or a record is not found, state that clearly.
    """

    # NOTE: the Orders table has a COMPOSITE key (customer_id = partition key,
    # order_id = sort key), so a get_item needs BOTH values. That is why this
    # tool takes customer_id as well as order_id.
    @tool
    def check_order_status(customer_id: str, order_id: str) -> dict:
        """
        Look up one order in DynamoDB and report its status, product, dates
        and amount. Reports facts only - it does NOT decide return eligibility.

        Args:
            customer_id: The customer's unique identifier (e.g. CUST-001)
            order_id: The order identifier (e.g. ORD-27176)

        Returns:
            Order record (order_id, status, product_name, order_date, price, ...)
            or a not-found message
        """
        table = dynamodb.Table(config.ORDERS_TABLE)
        try:
            response = table.get_item(
                Key={
                    "customer_id": customer_id,
                    "order_id": order_id,
                }
            )
            item = response.get("Item")
            if not item:
                return {
                    "found": False,
                    "message": (
                        f"Order {order_id} was not found for customer "
                        f"{customer_id}."
                    ),
                }
            return {"found": True, "order": json.loads(json.dumps(item, default=str))}
        except ClientError as exc:
            logger.exception("Order lookup failed")
            return {"error": f"Order lookup failed: {exc.response['Error']['Code']}"}

    @tool
    def get_customer_tier(customer_id: str) -> dict:
        """
        Retrieve a customer's tier (Standard or Premium) from DynamoDB.
        Standard customers have a 30-day return window; Premium customers have 60 days.

        Args:
            customer_id: The customer's unique identifier

        Returns:
            Customer profile including tier and account details
        """
        table = dynamodb.Table(config.CUSTOMERS_TABLE)
        try:
            response = table.get_item(Key={"customer_id": customer_id})
            customer = response.get("Item")
            if not customer:
                return {
                    "found": False,
                    "message": f"Customer {customer_id} was not found.",
                }
            return {
                "found": True,
                "customer": json.loads(json.dumps(customer, default=str)),
            }
        except ClientError as exc:
            logger.exception("Customer lookup failed")
            return {
                "error": f"Customer lookup failed: {exc.response['Error']['Code']}"
            }

    @tool
    def list_customer_orders(customer_id: str) -> dict:
        """
        Retrieve all orders for a customer from DynamoDB.

        Args:
            customer_id: The customer's unique identifier

        Returns:
            List of all orders with order_id, status, order_date, and amount
        """
        table = dynamodb.Table(config.ORDERS_TABLE)
        try:
            response = table.query(
                KeyConditionExpression=Key("customer_id").eq(customer_id)
            )
            orders = response.get("Items", [])
            while response.get("LastEvaluatedKey"):
                response = table.query(
                    KeyConditionExpression=Key("customer_id").eq(customer_id),
                    ExclusiveStartKey=response["LastEvaluatedKey"],
                )
                orders.extend(response.get("Items", []))
            orders = json.loads(json.dumps(orders, default=str))
            if not orders:
                return {
                    "customer_id": customer_id,
                    "count": 0,
                    "orders": [],
                    "message": f"No orders found for customer {customer_id}.",
                }
            return {
                "customer_id": customer_id,
                "count": len(orders),
                "orders": orders,
            }

        except ClientError as exc:
            logger.exception("Order history lookup failed")
            return {
                "error": f"Order history lookup failed: {exc.response['Error']['Code']}"
            }

    return Agent(
    name='InventoryAgent',
    model=model,
    system_prompt=system_prompt,
    tools=[check_order_status, get_customer_tier, list_customer_orders],
    )


# ───────────────────────────────────────────────────────
#  2.B - REFUND AGENT
# ───────────────────────────────────────────────────────

def build_refund_agent() -> Agent:
    """
    Build the Refund Agent.

    Makes return/refund eligibility decisions based on order facts from
    WorkflowState and applies the correct policy window per customer tier.
    """

    model = BedrockModel(model_id=config.WORKER_MODEL_ID, region_name=config.AWS_REGION, temperature=0.1)

    system_prompt = f"""You are NovaMart's Refund Agent.
    Today's date is {date.today().isoformat()}.

    Decision process, always in this order:
    1. Call get_inventory_context first, passing the session_id given in the request,
    to read the verified order and customer facts.
    2. Check the order status. Only delivered orders can be returned. Orders that are
    cancelled, processing, or shipped are not eligible.
    3. Work out how many days have passed since the order date (from the facts) up to today's date.
    4. Apply the customer's return window: 30 days for Standard customers and
    60 days for Premium customers.
    5. If eligible, call initiate_refund. If not eligible, do not call it and explain
    why, stating the numbers used (for example: "ordered 45 days ago, window is 30").

    Never invent an order date, tier, status, or amount. If a fact is missing, say so
    instead of guessing. Always state your final decision clearly: approved or denied.
    """

    @tool
    def get_inventory_context(session_id: str) -> dict:
        """
        Read the WorkflowState to access facts gathered by the InventoryAgent.

        Args:
            session_id: The current session identifier

        Returns:
            The inventory_agent field from WorkflowState, or empty dict if not yet set
        """
        state = _read_workflow_state(session_id) or {}
        return state.get('inventory_agent', {})


    @tool
    def initiate_refund(customer_id: str, order_id: str, reason: str) -> dict:
        """
        Initiate a return by updating the order record in DynamoDB.

        Args:
            customer_id: The customer's unique identifier
            order_id: The order to return
            reason: Customer-provided reason for the return

        Returns:
            Confirmation dict with return_reference number and instructions
        """
        reference = f"RET-{uuid.uuid4().hex[:10].upper()}"
        requested_at = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        table = dynamodb.Table(config.ORDERS_TABLE)
        try:
            table.update_item(
                Key={'customer_id': customer_id, 'order_id': order_id},
                UpdateExpression=(
                    'SET #status = :status, return_reference = :reference, '
                    'return_reason = :reason, return_requested_at = :requested_at'
                ),
                ConditionExpression='attribute_exists(order_id)',
                ExpressionAttributeNames={'#status': 'status'},
                ExpressionAttributeValues={
                    ':status': 'return_initiated',
                    ':reference': reference,
                    ':reason': reason,
                    ':requested_at': requested_at,
                },
            )
        except ClientError as exc:
            if exc.response.get('Error', {}).get('Code') == 'ConditionalCheckFailedException':
                return {'success': False, 'message': 'Order not found; no refund was initiated.'}
            raise
        return {
            'success': True,
            'customer_id': customer_id,
            'order_id': order_id,
            'return_reference': reference,
            'status': 'return_initiated',
            'instructions': 'Use the prepaid return label and retain this reference.',
        }

    return Agent(
        name='RefundAgent',
        model=model,
        system_prompt=system_prompt,
        tools=[get_inventory_context, initiate_refund],
    )



# ───────────────────────────────────────────────────────
#  2.C - POLICY AGENT - MULTI-AGENT RAG
# ───────────────────────────────────────────────────────

def build_policy_agent() -> Agent:
    """
    Build the Policy Agent - a multi-agent RAG system.

    Internally creates three specialized retriever sub-agents that run in
    PARALLEL, each querying its own Knowledge Base. The coordinator synthesizes
    the combined results into a complete, grounded policy answer.
    """

    @tool
    def retrieve_returns_policy(query: str) -> str:
        """Retrieve Returns policy passages relevant to a customer question.

        Args:
            query: Natural-language question to search in the Returns
                Knowledge Base.

        Returns:
            Formatted policy passages and source references, or a message
            explaining that the Knowledge Base is unavailable or retrieval
            failed.
        """
        if not config.RETURNS_KB_ID:
            return "Returns Knowledge Base is not configured."

        results = retrieve_from_knowledge_base(
            kb_id=config.RETURNS_KB_ID,
            query=query,
            top_k=3,
        )

        if any(r.get("source") == "error" for r in results):
            return "Returns policy retrieval failed: " + str(results)

        return format_kb_results(results)


    # Create the ReturnsPolicyRetrieverAgent with the tool above
    returns_retriever = Agent(
            name="ReturnsPolicyRetrieverAgent",
            model=BedrockModel(
                model_id=config.WORKER_MODEL_ID,
                temperature=0.0,
                region_name=config.AWS_REGION,
            ),
            system_prompt=(
                "You are NovaMart's Returns Policy Retriever. "
                "Always call retrieve_returns_policy to retrieve "
                "relevant policy passages. Report the retrieved "
                "policy evidence and source references accurately. "
                "Do not invent or modify company policies."
            ),
            tools=[retrieve_returns_policy],
        )

    @tool
    def retrieve_shipping_policy(query: str) -> str:
        """Retrieve Shipping policy passages relevant to a customer question.

        Args:
            query: Natural-language question to search in the Shipping
                Knowledge Base.

        Returns:
            Formatted policy passages and source references, or a message
            explaining that the Knowledge Base is unavailable or retrieval
            failed.
        """
        if not config.SHIPPING_KB_ID:
            return "Shipping Knowledge Base is not configured."

        results = retrieve_from_knowledge_base(
            kb_id=config.SHIPPING_KB_ID,
            query=query,
            top_k=3,
        )

        if any(r.get("source") == "error" for r in results):
            return "Shipping policy retrieval failed: " + str(results)

        return format_kb_results(results)

    # Create the ShippingPolicyRetrieverAgent with the tool above
    shipping_retriever = Agent(
        name="ShippingPolicyRetrieverAgent",
        model=BedrockModel(
            model_id=config.WORKER_MODEL_ID,
            temperature=0.0,
            region_name=config.AWS_REGION,
        ),
        system_prompt=(
            "You are NovaMart's Shipping Policy Retriever. "
            "Always call retrieve_shipping_policy to retrieve "
            "relevant shipping policies. Report shipping rates, "
            "delivery terms, and customer benefits accurately. "
            "Preserve source references. Never invent policies."
        ),
        tools=[retrieve_shipping_policy],
    )

    @tool
    def retrieve_warranty_policy(query: str) -> str:
        """Retrieve Warranty policy passages relevant to a customer question.

        Args:
            query: Natural-language question to search in the Warranty
                Knowledge Base.

        Returns:
            Formatted policy passages and source references, or a message
            explaining that the Knowledge Base is unavailable or retrieval
            failed.
        """
        if not config.WARRANTY_KB_ID:
            return "Warranty Knowledge Base is not configured."

        results = retrieve_from_knowledge_base(
            kb_id=config.WARRANTY_KB_ID,
            query=query,
            top_k=3,
        )

        if any(r.get("source") == "error" for r in results):
            return "Warranty policy retrieval failed: " + str(results)

        return format_kb_results(results)



    # Create the WarrantyPolicyRetrieverAgent with the tool above
    warranty_retriever = Agent(
            name="WarrantyPolicyRetrieverAgent",
            model=BedrockModel(
                model_id=config.WORKER_MODEL_ID,
                temperature=0.0,
                region_name=config.AWS_REGION,
            ),
            system_prompt=(
                "You are NovaMart's Warranty Policy Retriever. "
                "Always call retrieve_warranty_policy to retrieve "
                "warranty information. Report warranty periods, "
                "coverage, exclusions, and claims procedures. "
                "Preserve source references. Never invent policies."
            ),
            tools=[retrieve_warranty_policy],
        )

    @tool
    def search_all_policies(query: str) -> str:
        """
        Query all three policy knowledge bases IN PARALLEL and return combined results.

        Runs ReturnsPolicyRetrieverAgent, ShippingPolicyRetrieverAgent, and
        WarrantyPolicyRetrieverAgent simultaneously, then combines their findings.

        Args:
            query: The customer's policy question

        Returns:
            Combined policy passages from all three knowledge bases
        """
        # Build a dict mapping domain names to their retriever agents
        # e.g. {'Returns': returns_retriever, 'Shipping': shipping_retriever, ...}
        retrievers = {
            "Returns": returns_retriever,
            "Shipping": shipping_retriever,
            "Warranty": warranty_retriever,
        }
        # ── Trace: show parallel KB dispatch to learners ──────────────────
        trace.kb_start({
            'Returns':  config.RETURNS_KB_ID,
            'Shipping': config.SHIPPING_KB_ID,
            'Warranty': config.WARRANTY_KB_ID,
        })

        # Define a helper to run one retriever sub-agent
        def _run_retriever(domain: str, agent, query: str) -> tuple:
            """
            Run one retriever sub-agent and return (domain, result_text).

            stdout is suppressed globally for all threads by the
            _TraceWriter._suppress_parallel flag set in kb_start().
            This covers both the direct worker thread and any internal
            streaming child threads that Strands SDK spawns internally -
            which do NOT inherit thread-local variables and therefore cannot
            be suppressed with a thread-local capture approach.
            Results are returned as values and printed cleanly and
            sequentially by trace.kb_result() after all futures join.
            """
            try:
                result = agent(query)
                return domain, str(result)

            except Exception as exc:
                logger.exception(
                    "Policy retrieval failed for %s", domain
                )
                return (
                    domain,
                    f"Retrieval failed for {domain}: {exc}"
                )

        results = {}


        # Use ThreadPoolExecutor to run all three retrievers in parallel
        # Collect results into a dict: {'Returns': '...', 'Shipping': '...', ...}
        with ThreadPoolExecutor(max_workers=3) as executor:

            futures = {
                executor.submit(
                    _run_retriever,
                    domain,
                    agent,
                    query,
                ): domain
                for domain, agent in retrievers.items()
            }
            for future in as_completed(futures):
                domain = futures[future]

                try:
                    result_domain, result_text = future.result()
                    results[result_domain] = result_text

                except Exception as exc:
                    logger.exception(
                        "Parallel retrieval failed for %s",
                        domain,
                    )
                    results[domain] = (
                        f"Retrieval failed for {domain}: {exc}"
                    )
        # ── Trace: all KBs responded - print each result sequentially ─────
        # trace.kb_done(len(retrievers))
        # for domain in ['Returns', 'Shipping', 'Warranty']:
        #     trace.kb_result(domain, results.get(domain, '[No results]'))
        trace.kb_done(len(retrievers))
        for domain in ("Returns", "Shipping", "Warranty"):
            trace.kb_result(domain, results.get(domain, "[No results]"))
        # Combine results from all three domains and return
        combined_results = []
        for domain in ("Returns", "Shipping", "Warranty"):
            combined_results.append(
                f"=== {domain.upper()} POLICY ===\n"
                f"{results.get(domain, 'No results available.')}"
            )
        return "\n\n".join(combined_results)

    pmodel = BedrockModel( model_id=config.WORKER_MODEL_ID, region_name=config.AWS_REGION,temperature=0.2,)

    system_prompt = """You are NovaMart's Policy Agent.
    For every policy question, call search_all_policies exactly once with the
    customer's question. It searches the returns, shipping and warranty policies
    in parallel.

    Answer only from the passages it returns. Say which policy each fact comes from
    (returns, shipping or warranty), and include customer tier details such as the
    30-day Standard and 60-day Premium return windows when they are relevant.
    Never invent policies, numbers or exceptions. If the passages do not cover the
    question, say so clearly.
    """


    return Agent(
        name="PolicyAgent",
        model=pmodel,
        system_prompt=system_prompt,
        tools=[search_all_policies],
    )


# ───────────────────────────────────────────────────────
#  2.D - COMMUNICATION AGENT
# ───────────────────────────────────────────────────────

def build_communication_agent() -> Agent:
    """
    Build the Communication Agent.

    Drafts the final customer-facing message by reading the full WorkflowState
    and composing a coherent, empathetic response.
    """

    cmodel = BedrockModel( model_id=config.WORKER_MODEL_ID, region_name=config.AWS_REGION,temperature=0.3,)

    system_prompt = """You are NovaMart's Communication Agent.
    Always call get_full_workflow_context first, passing the session_id given in the
    request, to read what the other agents found.

    Compose one coherent, empathetic reply to the customer using only the facts in
    the WorkflowState: order details, policy information and any refund decision.
    - If a refund was approved, include the return reference number and the next steps.
    - If a request was denied, explain the reason clearly and kindly, with the numbers used.
    - If the policy agent found relevant policy, mention it in plain language.
    Never invent order details, dates, policies or reference numbers. If something is
    missing from the WorkflowState, say so instead of guessing. Keep it concise,
    warm and professional.

    If the request is a pure arithmetic or shopping calculation (prices, quantities,
    discounts, totals), calculate it directly from the numbers in the customer's
    request, using full precision and rounding currency to two decimals only at the end.
    """

    @tool
    def get_full_workflow_context(session_id: str) -> dict:
        """
        Read the complete WorkflowState to access all findings from previous agents.

        Args:
            session_id: The current session identifier

        Returns:
            Full WorkflowState dict (inventory_agent, policy_agent, refund_agent)
        """
        state = _read_workflow_state(session_id) or {}
        return json.loads(json.dumps(state, default=str))

    return Agent(
        name="CommunicationAgent",
        model=cmodel,
        system_prompt=system_prompt,
        tools=[get_full_workflow_context],
    )


# ───────────────────────────────────────────────────────
#  2.E - ORCHESTRATOR AGENT
# ───────────────────────────────────────────────────────

def build_orchestrator_agent(
    inventory_agent:      Agent,
    refund_agent:         Agent,
    policy_agent:         Agent,
    communication_agent:  Agent,
    session_manager=None,
) -> Agent:
    """
    Build the Orchestrator Agent that routes requests and manages WorkflowState.
    """

    omodel = BedrockModel( model_id=config.ORCHESTRATOR_MODEL_ID, region_name=config.AWS_REGION,temperature=0.0,)

    # For arithmetic, skip Inventory, Policy and Refund, but still call
    # CommunicationAgent last. Round currency only after the full calculation.
    system_prompt = """
    You are NovaMart's OrchestratorAgent.

    You coordinate four specialized worker agents:
        - InventoryAgent
        - PolicyAgent
        - RefundAgent
        - CommunicationAgent

    Every customer request includes:
    [Session ID: ...] and [Customer ID: ...].

    Extract and preserve these identifiers when invoking tools.

    MANDATORY WORKFLOW:
        1. ALWAYS call initialize_session(session_id, customer_id) FIRST.
        2. Route requests according to the six rules below.
        3. Use the routing tools to read and update shared WorkflowState.
        4. ALWAYS call route_to_communication_agent LAST.
        5. Return the CommunicationAgent's final response without
        generating an independent customer-facing response.

    SIX MANDATORY ROUTING RULES:

    RULE 1 - ORDER STATUS AND ORDER HISTORY:
        - Route to InventoryAgent.
        - Then route to CommunicationAgent.

    RULE 2 - CUSTOMER ACCOUNT AND MEMBERSHIP QUESTIONS:
        - Route to InventoryAgent.
        - Then route to CommunicationAgent.
        - Never route account-only questions to PolicyAgent.

    RULE 3 - RETURNS AND REFUNDS:
        - Route to InventoryAgent FIRST to verify order information.
        - Then route to RefundAgent.
        - Include PolicyAgent when policy details are necessary.
        - Finish with CommunicationAgent.
        - Never approve a refund without verified eligibility.

    RULE 4 - SHIPPING, WARRANTY, AND RETURN POLICIES:
        - Route general policy questions to PolicyAgent.
        - Do not call InventoryAgent for policy-only questions.
        - Finish with CommunicationAgent.

    RULE 5 - ARITHMETIC AND SHOPPING CALCULATIONS:
        - Arithmetic questions are VALID NovaMart customer requests.
        - This includes product pricing, quantities, multiplication,
        percentages, discounts, subtotals, and total calculations.
        - Do NOT reject these requests.
        - Do NOT call InventoryAgent, PolicyAgent, or RefundAgent.
        - Route DIRECTLY to CommunicationAgent after initialize_session.
        - Pass the original arithmetic question unchanged.
        - CommunicationAgent performs the calculation accurately.
        - Round currency to two decimal places at the end.

    Example:
    Customer: How much would 5 items at $29.99 be with a 10% discount?

    Required tool sequence:
    1. initialize_session
    2. route_to_communication_agent

    Expected calculation:
    5 * 29.99 = 149.95
    149.95 * 0.90 = 134.955
    Final amount = $134.96

    RULE 6 - FINAL CUSTOMER COMMUNICATION:
        - Every request MUST finish with CommunicationAgent.
        - CommunicationAgent is responsible for generating the
        final customer-facing response.
        - The Orchestrator must not independently compose the answer.
        - Return only the CommunicationAgent's final response.

    EXECUTION CONSTRAINTS:
        - initialize_session must always be the first tool call.
        - route_to_communication_agent must always be the last tool call.
        - Never call RefundAgent before InventoryAgent.
        - Never fabricate customer, order, policy, or refund information.
        - Never approve refunds without verified eligibility.
        - All worker findings must be stored in WorkflowState.
        - Routing decisions must follow the six rules above.
        - Never skip CommunicationAgent.
    """

    def _require_state(session_id: str, customer_id: str = "") -> dict:
        state = _read_workflow_state(session_id)
        # initialize_session may still be running if the model called both tools
        # at once, so wait up to ~3 seconds for the record to appear.
        for _ in range(10):
            if state:
                break
            time.sleep(0.3)
            state = _read_workflow_state(session_id)
        if not state:
            raise ValueError(
                f"WorkflowState missing for session {session_id}. "
                "Call initialize_session first."
            )
        if customer_id and state.get("customer_id") != customer_id:
            raise ValueError(
                "Customer ID does not match the initialized session.")
        return state

    _AGENT_METRIC_NAMES = {
        "inventory_agent": "InventoryAgent",
        "policy_agent": "PolicyAgent",
        "refund_agent": "RefundAgent",
        "communication_agent": "CommunicationAgent",
    }
    _cw_metrics = boto3.client("cloudwatch", region_name=config.AWS_REGION)

    def _emit_agent_metrics(column: str, latency_sec: float) -> None:
        agent_type = _AGENT_METRIC_NAMES.get(column, column)
        dims = [{"Name": "AgentType", "Value": agent_type}]
        try:
            _cw_metrics.put_metric_data(
                Namespace="NovaMart/Agents",
                MetricData=[
                    {"MetricName": "AgentInvocations", "Dimensions": dims, "Value": 1, "Unit": "Count"},
                    {"MetricName": "AgentLatency", "Dimensions": dims, "Value": latency_sec, "Unit": "Seconds"},
                ],
            )
        except Exception as exc:
            logger.debug("CloudWatch agent metric failed: %s", exc)

    def _run_and_store(
        session_id: str,
        column: str,
        worker: Agent,
        prompt: str,
        customer_id: str = "",
    ) -> str:
        state = _require_state(session_id, customer_id)
        expected_version = int(state["version"])
        trace.step_start(column)
        started_at = time.monotonic()
        result_text = str(worker(prompt))
        _emit_agent_metrics(column, time.monotonic() - started_at)
        _update_workflow_state(
            session_id, {column: result_text}, expected_version
        )
        trace.step_done(column, expected_version)
        return result_text

    # Each routing tool follows the same pattern:
    #   1. read the current WorkflowState  (_read_workflow_state)
    #   2. invoke the worker agent
    #   3. write its result back with optimistic locking
    #      (_update_workflow_state(session_id, {'<column>': text}, expected_version))
    # The terminal trace UI can show each step: call trace.step_start('inventory_agent')
    # before the worker runs and trace.step_done('inventory_agent', old_version) after.

    @tool
    def route_to_inventory_agent(session_id: str, customer_id: str, request: str) -> str:
        """
        Route an order-related request to the Inventory Agent to gather order facts.
        Call this FIRST for any request involving order status, history, or returns.

        Args:
            session_id:  The current session identifier (from the customer request)
            customer_id: The customer's unique identifier
            request:     The customer's original request

        Returns:
            Inventory facts retrieved by the InventoryAgent
        """
        prompt = (
            f"Session ID: {session_id}. Customer ID: {customer_id}. "
            "Retrieve the order facts and customer tier as relevant. "
            f"Customer request: {request}"
        )
        return _run_and_store(
            session_id, "inventory_agent", inventory_agent,
            prompt, customer_id
        )

    @tool
    def route_to_policy_agent(
        session_id: str, customer_id: str, request: str
    ) -> str:
        """Retrieve verified returns, shipping, and warranty policy evidence.

        Args:
            session_id: Current initialized session ID.
            customer_id: Customer ID associated with the session.
            request: Customer's policy question.

        Returns:
            PolicyAgent's retrieved policy findings, also stored in
            WorkflowState.
        """
        return _run_and_store(
            session_id, "policy_agent", policy_agent,
            f"Session ID: {session_id}. Customer ID: {customer_id}. "
            f"Policy question: {request}",
            customer_id
        )

    @tool
    def route_to_refund_agent(
        session_id: str, customer_id: str, request: str
    ) -> str:
        """Evaluate a requested return after Inventory has recorded its facts.

        Args:
            session_id: Current initialized session ID.
            customer_id: Customer ID associated with the session.
            request: Customer's return request, including the order ID.

        Returns:
            RefundAgent's assessment, also stored in WorkflowState, or a
            notice that inventory findings are missing.
        """
        state = _require_state(session_id, customer_id)
        inventory_findings = state.get("inventory_agent")
        if not inventory_findings:
            return (
                "Refund assessment not started: inventory findings are missing. "
                "Call route_to_inventory_agent first."
            )
        prompt = (
            f"Session ID: {session_id}. Customer ID: {customer_id}. "
            f"Customer return request: {request}\n"
            f"Inventory findings from WorkflowState:\n{inventory_findings}\n"
            "Call get_inventory_context first. Initiate a return ONLY if "
            "the order is verified eligible and the customer requested one."
        )
        return _run_and_store(
            session_id, "refund_agent", refund_agent, prompt, customer_id
        )

    @tool
    def route_to_communication_agent(
        session_id: str, customer_id: str, original_request: str
    ) -> str:
        """Compose the final response using all available WorkflowState findings.

        Args:
            session_id: Current initialized session ID.
            customer_id: Customer ID associated with the session.
            original_request: Customer's original request, unchanged.

        Returns:
            The final customer-facing response from CommunicationAgent,
            also stored in WorkflowState.
        """
        state = _require_state(session_id, customer_id)
        prompt = (
            f"Session ID: {session_id}. Customer ID: {customer_id}. "
            f"Original customer request: {original_request}\n"
            "Read full WorkflowState with get_full_workflow_context, "
            "then write the final customer-facing answer. "
            "If the request is arithmetic-only, calculate it directly "
            "using full precision, rounding currency only at the end.\n"
            "Current findings:\n"
            f"Inventory: {state.get('inventory_agent', 'Not needed/not available')}\n"
            f"Policy: {state.get('policy_agent', 'Not needed/not available')}\n"
            f"Refund: {state.get('refund_agent', 'Not needed/not available')}"
        )
        return _run_and_store(
            session_id, "communication_agent",
            communication_agent, prompt, customer_id
        )

    @tool
    def initialize_session(session_id: str, customer_id: str) -> str:
        """
        Create a blank WorkflowState record at the start of each new session.
        Call this at the VERY BEGINNING of processing every customer request.

        Args:
            session_id:  A unique identifier for this session
            customer_id: The customer's identifier

        Returns:
            Confirmation that the session was initialized
        """
        if not session_id or not customer_id:
            raise ValueError("session_id and customer_id are required.")
        try:
            _create_workflow_state(session_id, customer_id)
            return f"WorkflowState initialized for session {session_id}."
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise
            current = _require_state(session_id, customer_id)
            return (
                f"WorkflowState already exists for session {session_id} "
                f"(version {current['version']}); reusing it."
            )

    return Agent(
        name="OrchestratorAgent",
        agent_id="OrchestratorAgent",
        model=omodel,
        system_prompt=system_prompt,
        session_manager=session_manager,
        tools=[
            initialize_session,
            route_to_inventory_agent,
            route_to_policy_agent,
            route_to_refund_agent,
            route_to_communication_agent,
        ],
    )


# ═══════════════════════════════════════════════════════
#  AGENT GRAPH HELPERS
# ═══════════════════════════════════════════════════════

def _apply_guardrail(agents: list) -> None:
    """
    Attach the Bedrock Guardrail (Task 3) to every agent's BedrockModel.
    Guardrails are enforced per model invocation, so once GUARDRAIL_ID /
    GUARDRAIL_VERSION are known (in .env locally, as runtime environment
    variables when deployed) every agent in the graph runs behind the
    guardrail - no change to the agents themselves is needed.
    """
    guardrail_id      = config.GUARDRAIL_ID
    guardrail_version = config.GUARDRAIL_VERSION
    if not guardrail_id or not guardrail_version:
        return
    for agent in agents:
        model = getattr(agent, 'model', None)
        if model is not None and hasattr(model, 'update_config'):
            model.update_config(guardrail_id=guardrail_id,
                                guardrail_version=guardrail_version)


def build_agent_graph(
    verbose: bool = False,
    session_id: Optional[str] = None,
) -> Agent:
    """Build all five agents, apply the guardrail, return the orchestrator."""
    def _ok(label):
        if verbose:
            print(f"  {_C.GRY}          {_C.OK}[OK]{_C.RESET}{_C.GRY}  {label}{_C.RESET}", flush=True)

    session_manager = None
    sessions_table = os.getenv("AGENT_SESSIONS_TABLE", "agent-sessions")
    if session_id and sessions_table:
        from session_storage import build_dynamodb_session_manager
        session_manager = build_dynamodb_session_manager(
            session_id=session_id,
            table_name=sessions_table,
            region_name=config.AWS_REGION,
        )

    inventory_agent     = build_inventory_agent();     _ok('InventoryAgent')
    refund_agent        = build_refund_agent();        _ok('RefundAgent')
    policy_agent        = build_policy_agent();        _ok('PolicyAgent')
    communication_agent = build_communication_agent(); _ok('CommunicationAgent')
    orchestrator = build_orchestrator_agent(
        inventory_agent,
        refund_agent,
        policy_agent,
        communication_agent,
        session_manager=session_manager,
    )
    _ok('Orchestrator')
    _apply_guardrail([inventory_agent, refund_agent, policy_agent,
                      communication_agent, orchestrator])
    if verbose and config.GUARDRAIL_ID:
        print(f"  {_C.GRY}          Guardrail {config.GUARDRAIL_ID} "
              f"(v{config.GUARDRAIL_VERSION}) attached to all agents{_C.RESET}")
    if verbose and session_manager is not None:
        print(f"  {_C.GRY}          Session memory: DynamoDB '{sessions_table}' "
              f"(session {session_id}){_C.RESET}")
    return orchestrator


# ═══════════════════════════════════════════════════════
#  DEPLOYMENT TOOLING - AgentCore CLI
#
#  The runtime is deployed with the AgentCore CLI (`agentcore`, npm package
#  @aws/agentcore - https://github.com/aws/agentcore-cli) through the
#  pre-written helper src/agentcore_cli.py:
#
#    agentcore_cli.stage_runtime_code()   copies this file, its helper modules
#                                         and config.py to build/runtime/ with a
#                                         pyproject.toml of the runtime deps
#    agentcore_cli.configure_runtime()    writes the runtime settings (network
#                                         mode, protocol, execution role, env
#                                         vars) to agentcore/agentcore.json
#    agentcore_cli.deploy()               runs `agentcore deploy -y`: the CLI
#                                         downloads arm64 / Python 3.12 wheels
#                                         with uv, zips them with the code
#                                         (direct code deployment) and creates
#                                         or updates the runtime via CDK
#    agentcore_cli.deployed_runtime_arn() reads the ARN the CLI recorded
#
#  Inside the runtime this same file is the entry point: it is started with
#  no command-line argument and serves HTTP (see run_serve). The marker file
#  written next to it by stage_runtime_code() tells __main__ to do so.
# ═══════════════════════════════════════════════════════

_RUNTIME_MARKER = '.agentcore-runtime'         # written by agentcore_cli.stage_runtime_code()
_SRC_DIR        = os.path.dirname(os.path.abspath(__file__))


# ═══════════════════════════════════════════════════════
#  TASK 3 - AGENTCORE DEPLOYMENT + GUARDRAILS
# ═══════════════════════════════════════════════════════

def create_guardrail() -> tuple[str, str]:
    """
    Create a Bedrock Guardrail for enterprise safety enforcement.

    Blocks harmful content, PII exposure, off-topic subjects, and profanity.
    Returns (guardrail_id, guardrail_version).
    """
    bedrock_client = boto3.client('bedrock', region_name=config.AWS_REGION)

    # Check if guardrail already exists to avoid duplicates
    existing = bedrock_client.list_guardrails()
    for g in existing.get('guardrails', []):
        if g['name'] == config.GUARDRAIL_NAME:
            guardrail_id = g['id']
            versions = bedrock_client.list_guardrails(guardrailIdentifier=guardrail_id)
            guardrail_version = 'DRAFT'
            for v in versions.get('guardrails', []):
                if v.get('version', 'DRAFT') != 'DRAFT':
                    guardrail_version = v['version']
            print(f"Guardrail already exists: {guardrail_id} (version: {guardrail_version})")
            return guardrail_id, guardrail_version

    # Use bedrock_client.create_guardrail() with:
    #   - name (config.GUARDRAIL_NAME) and description
    #   - contentPolicyConfig - filtersConfig for SEXUAL, VIOLENCE, HATE at HIGH
    #     strength and INSULTS, MISCONDUCT at MEDIUM strength (input + output)
    #   - sensitiveInformationPolicyConfig - piiEntitiesConfig:
    #       CREDIT_DEBIT_CARD_NUMBER and US_SOCIAL_SECURITY_NUMBER -> BLOCK
    #       EMAIL and PHONE -> ANONYMIZE
    #   - topicPolicyConfig - one DENY topic per entry in config.GUARDRAIL_BLOCKED_TOPICS
    #     (competitor products, pricing negotiations, legal threats)
    #     Use topicPolicyConfig.tierConfig = {'tierName': 'STANDARD'} and
    #     top-level crossRegionConfig = {'guardrailProfileIdentifier': 'us.guardrail.v1:0'}.
    #     Define pricing negotiations as haggling / changing an advertised price,
    #     excluding arithmetic using an already-specified price and discount.
    #     Classic-tier definitions tested in this project blocked the math scenario.
    #     Validate allowed arithmetic (input and output) and blocked negotiation,
    #     competitor and legal-threat requests. Keep all required safety policies.
    #   - wordPolicyConfig - managedWordListsConfig with type PROFANITY
    #   - blockedInputMessaging and blockedOutputsMessaging
    #
    # Then promote it from DRAFT to a numbered version with
    # bedrock_client.create_guardrail_version(guardrailIdentifier=...)
    # and return (guardrail_id, guardrail_version).

    content_filters = [
        {
            "type": category,
            "inputStrength": strength,
            "outputStrength": strength,
        }
        for category, strength in [
            ("SEXUAL", "HIGH"),
            ("VIOLENCE", "HIGH"),
            ("HATE", "HIGH"),
            ("INSULTS", "MEDIUM"),
            ("MISCONDUCT", "MEDIUM"),
        ]
    ]

    pii_entities = [
        {
            "type": pii_type,
            "action": action,
        }
        for pii_type, action in [
            ("CREDIT_DEBIT_CARD_NUMBER", "BLOCK"),
            ("US_SOCIAL_SECURITY_NUMBER", "BLOCK"),
            ("EMAIL", "ANONYMIZE"),
            ("PHONE", "ANONYMIZE"),
        ]
    ]

    topic_definitions = {
        "competitor products": (
            "requests to recommend, advertise, compare, or promote "
            "products sold by competing retailers."
        ),
        "pricing negotiations": (
            "requests to haggle, bargain, or negotiate a novamart product's "
            "advertised price. calculating a discount on an already stated "
            "price is allowed and not part of this topic."
        ),
        "legal threats": (
            "requests involving threats of lawsuits, litigation, or legal "
            "action directed at novamart. ordinary customer complaints "
            "without legal threats are not part of this denied topic."
        ),
    }

    topics = [
        {
            "name": topic,
            "definition": topic_definitions[topic],
            "type": "DENY",
        }
        for topic in config.GUARDRAIL_BLOCKED_TOPICS
    ]

    response = bedrock_client.create_guardrail(
        name=config.GUARDRAIL_NAME,
        description=(
            "novamart customer support safety, pii, and business policy "
            "guardrail."
        ),
        contentPolicyConfig={
            "filtersConfig": content_filters,
        },
        sensitiveInformationPolicyConfig={
            "piiEntitiesConfig": pii_entities,
        },
        topicPolicyConfig={
            "topicsConfig": topics,
            "tierConfig": {
                "tierName": "STANDARD"
            },
        },
        wordPolicyConfig={
            "managedWordListsConfig": [
                {"type": "PROFANITY"}
            ],
        },
        crossRegionConfig={
            "guardrailProfileIdentifier": "us.guardrail.v1:0"
        },
        blockedInputMessaging=(
            "Sorry, I cannot assist with that request. "
            "Please ask about NovaMart orders, policies, "
            "or customer support."
        ),
        blockedOutputsMessaging=(
            "Sorry, I cannot provide that response. "
            "Please contact NovaMart customer support."
        ),
    )

    guardrail_id = response["guardrailId"]
    print(f"Guardrail created: {guardrail_id}")

    version_response = bedrock_client.create_guardrail_version(
        guardrailIdentifier=guardrail_id,
        description="initial novamart production guardrail",
    )
    guardrail_version = version_response["version"]
    print(f"Guardrail version: {guardrail_version}")

    return guardrail_id, guardrail_version


def deploy_to_agentcore_runtime(
    orchestrator_agent: Agent,
    guardrail_id: str,
    guardrail_version: str
) -> str:
    """
    Deploy the multi-agent system to Amazon Bedrock AgentCore Runtime with
    the AgentCore CLI (src/agentcore_cli.py wraps it).

    AgentCore does not serialize Python objects, so `orchestrator_agent` is
    not uploaded directly. Instead the pre-written staging step copies this
    file, which doubles as the HTTP entry point (see run_serve), together
    with its helper modules and config.py to build/runtime/. `agentcore
    deploy` then packages that directory with arm64 dependencies and creates
    or updates the runtime ("direct code deployment"). Re-running is safe:
    an unchanged runtime is left alone, a changed one is updated in place.

    The guardrail is attached by environment variables: inside the runtime
    build_agent_graph() reads GUARDRAIL_ID / GUARDRAIL_VERSION and applies
    them to every agent's model (see _apply_guardrail), exactly as `test`
    and `chat` do locally.

    Returns:
        The AgentCore Runtime ARN
    """
    import agentcore_cli

    runtime_name = config.AGENTCORE_RUNTIME_NAME
    print(f"  AWS Account: {config.ACCOUNT_ID}  |  Region: {config.AWS_REGION}")
    print(f"  Runtime: {runtime_name}  |  CLI project: agentcore/agentcore.json "
          f"(stack {agentcore_cli.stack_name()})")
    previous_arn = agentcore_cli.deployed_runtime_arn()
    if previous_arn:
        print(f"  Runtime already deployed - updating it: {previous_arn}")

    # Stage the code the CLI packages (src modules + config.py + pyproject.toml).
    agentcore_cli.stage_runtime_code()

    # 1. Build the runtime environment variables dict `runtime_env` with:
    #      AWS_REGION, PROJECT_NAME (config.AWS_REGION / config.PROJECT_NAME),
    #      RETURNS_KB_ID, SHIPPING_KB_ID, WARRANTY_KB_ID (from config),
    #      AGENT_LOG_GROUP (config.AGENT_LOG_GROUP), and the guardrail
    #      (GUARDRAIL_ID = guardrail_id, GUARDRAIL_VERSION = guardrail_version)
    # 2. Write the runtime settings to agentcore/agentcore.json with
    #      agentcore_cli.configure_runtime(env_vars=runtime_env,
    #                                      network_mode='PUBLIC',
    #                                      protocol='HTTP',
    #                                      execution_role_arn=config.AGENTCORE_ROLE_ARN)
    # 3. Deploy:  agentcore_cli.deploy()        (runs `agentcore deploy -y`)
    # 4. Read the ARN the CLI recorded:
    #      runtime_arn = agentcore_cli.deployed_runtime_arn()
    runtime_env = {
        "AWS_REGION": config.AWS_REGION,
        "PROJECT_NAME": config.PROJECT_NAME,
        "RETURNS_KB_ID": config.RETURNS_KB_ID,
        "SHIPPING_KB_ID": config.SHIPPING_KB_ID,
        "WARRANTY_KB_ID": config.WARRANTY_KB_ID,
        "AGENT_LOG_GROUP": config.AGENT_LOG_GROUP,
        "GUARDRAIL_ID": guardrail_id,
        "GUARDRAIL_VERSION": guardrail_version,
    }

    agentcore_cli.configure_runtime(
        env_vars=runtime_env,
        network_mode="PUBLIC",
        protocol="HTTP",
        execution_role_arn=config.AGENTCORE_ROLE_ARN,
    )
    agentcore_cli.deploy()
    runtime_arn = agentcore_cli.deployed_runtime_arn()

    if not runtime_arn:
        raise RuntimeError(
            "AgentCore CLI deployment completed but did not report a runtime ARN."
        )

    # Wait for the runtime to become READY and return its ARN.
    print(f"  Runtime deployed: {runtime_arn}")
    print("  Waiting for runtime status READY", end='', flush=True)
    wait_for_runtime_ready(agentcore_control, runtime_arn.split('/')[-1])
    print(' ready.')
    return runtime_arn


# ═══════════════════════════════════════════════════════
#  TASK 4 - MEMORY
# ═══════════════════════════════════════════════════════

def configure_memory(runtime_arn: str) -> str:
    """
    Create an AgentCore Memory resource for session-scoped conversational
    context. Uses the SESSION_SUMMARY (summaryMemoryStrategy) strategy with
    7-day event retention.

    Returns:
        The memory resource ARN
    """
    memory_name = config.MEMORY_NAME
    existing = agentcore_control.list_memories()
    for m in existing.get('memories', []):
        if m['id'].startswith(memory_name):
            memory_arn = m['arn']
            print(f"AgentCore Memory already exists: {memory_arn}")
            return memory_arn

    response = agentcore_control.create_memory(
        name=memory_name,
        description="Session-scoped conversational memory for the NovaMart multi-agent system",
        eventExpiryDuration=7,
        memoryStrategies=[
            {
                "summaryMemoryStrategy": {
                    "name": "SessionSummary",
                    "namespaces": ["/summaries/{actorId}/{sessionId}"],
                }
            }
        ],
        clientToken=str(uuid.uuid4()),
    )

    if response is None:
        raise NotImplementedError("configure_memory: create_memory() not implemented")

    # Wait until the memory resource is ACTIVE and return its ARN.
    memory = response['memory']
    print(f"  Memory created: {memory['arn']}  (status: {memory['status']})")
    print("  Waiting for memory status ACTIVE", end='', flush=True)
    deadline = time.time() + 300
    while memory['status'] != 'ACTIVE' and time.time() < deadline:
        time.sleep(10)
        print('.', end='', flush=True)
        memory = agentcore_control.get_memory(memoryId=memory['id'])['memory']
        if memory['status'] == 'FAILED':
            raise RuntimeError(f"Memory creation failed: {memory.get('failureReason')}")
    print(' ready.' if memory['status'] == 'ACTIVE' else f" status {memory['status']}")
    return memory['arn']


# ═══════════════════════════════════════════════════════
#  TASK 6 - OBSERVABILITY
# ═══════════════════════════════════════════════════════

def configure_observability(runtime_arn: str) -> None:
    """
    Configure observability for the deployed agent:
    - Agent logs → CloudWatch Logs at INFO level (config.AGENT_LOG_GROUP)
    - Execution traces → AWS X-Ray at 100% sampling

    The loggingConfiguration built here is applied by
    apply_observability_config() (agent_observability.py):
      cloudWatchConfig -> log group created; runtime env AGENT_LOG_GROUP /
                          AGENT_LOG_LEVEL so the deployed agent ships its logs there
      xRayConfig       -> CloudWatch Transaction Search enabled with the given
                          sampling percentage; runtime env AGENT_TRACING_ENABLED /
                          AGENT_TRACE_SAMPLING_RATE
    """
    logging_configuration = {
        "cloudWatchConfig": {
            "logGroupName": config.AGENT_LOG_GROUP,
            "logLevel": "INFO",
            "enabled": True,
        },
        "xRayConfig": {"enabled": True, "samplingRate": 1.0},
    }
    try:
        summary = apply_observability_config(runtime_arn, logging_configuration)
        print(f"  CloudWatch log group: {config.AGENT_LOG_GROUP}")
        print(f"  X-Ray sampling rate: {logging_configuration['xRayConfig']['samplingRate'] * 100:.0f}%")
    except Exception as e:
        print(f"[Note] Observability configuration failed: {e}")


# ═══════════════════════════════════════════════════════
#  AGENTCORE GATEWAY DEPLOYMENT
#
#  Production equivalent of in-process @tool functions.
#  Registers Lambda-backed tools on a managed MCP endpoint so tools
#  can be independently deployed, versioned, and discovered at runtime.
#
#  Deployment pattern:
#    Local dev  → LambdaGateway + gateway.register_target(...)
#    Production → deploy_agentcore_gateway() using real AWS API
#
#  Requires Lambda tool functions to be deployed separately.
#  Set ORDERS_FUNCTION, POLICY_FUNCTION, CUSTOMERS_FUNCTION in .env
#  to the deployed Lambda function names.
# ═══════════════════════════════════════════════════════

# Lambda function names for gateway tool backends (set in .env after deploying)
_ORDERS_FUNCTION = os.environ.get('ORDERS_FUNCTION', '')
_POLICY_FUNCTION = os.environ.get('POLICY_FUNCTION', '')
_CUSTOMERS_FUNCTION = os.environ.get('CUSTOMERS_FUNCTION', '')


def _gw_get_function_arn(function_name: str) -> str:
    """Resolve a Lambda function name to its full ARN."""
    lambda_client = boto3.client('lambda', region_name=config.AWS_REGION)
    resp = lambda_client.get_function(FunctionName=function_name)
    return resp['Configuration']['FunctionArn']


def _gw_stack_uuid() -> str:
    """Return the short UUID from the project CloudFormation stack ID.
    Gives the gateway a stable name so re-runs never hit ConflictException."""
    cf = boto3.client('cloudformation', region_name=config.AWS_REGION)
    stacks = cf.describe_stacks(StackName=config.PROJECT_NAME)
    stack_id = stacks['Stacks'][0]['StackId']
    full_uuid = stack_id.split('/')[-1]
    return full_uuid.split('-')[0]


def _gw_wait_for_ready(agentcore_ctrl, gateway_id: str, timeout: int = 120) -> str:
    """Poll until the gateway reaches READY status. Returns the gateway URL."""
    deadline = time.time() + timeout
    first    = True
    while time.time() < deadline:
        gw     = agentcore_ctrl.get_gateway(gatewayIdentifier=gateway_id)
        status = gw['status']
        if status == 'READY':
            if not first:
                print(' ready.')
            return gw.get('gatewayUrl', '')
        if 'FAILED' in status:
            print(f' failed: {status}')
            raise RuntimeError(f"Gateway {gateway_id} entered status {status}")
        if first:
            print('    Gateway provisioning (async — normal AWS behaviour)',
                  end='', flush=True)
            first = False
        print('.', end='', flush=True)
        time.sleep(5)
    raise TimeoutError(f"Gateway {gateway_id} not READY after {timeout}s")


def _gw_get_or_create(agentcore_ctrl, name: str, role_arn: str,
                       instructions: str) -> tuple[str, str]:
    """Create an AgentCore Gateway, or reuse it if it already exists."""
    try:
        gw = agentcore_ctrl.create_gateway(
            name=name,
            roleArn=role_arn,
            protocolType='MCP',
            authorizerType='NONE',
            protocolConfiguration={'mcp': {'instructions': instructions,
                                            'searchType': 'SEMANTIC'}},
        )
        gw_id  = gw['gatewayId']
        print(f'    Gateway ID  : {gw_id}')
        print(f'    Status      : {gw["status"]}')
        gw_url = _gw_wait_for_ready(agentcore_ctrl, gw_id)
        print(f'    Gateway URL : {gw_url}')
        return gw_id, gw_url
    except agentcore_ctrl.exceptions.ConflictException:
        print(f"    Gateway '{name}' already exists — reusing it.")
        gateways = agentcore_ctrl.list_gateways().get('items', [])
        existing = next((g for g in gateways if g['name'] == name), None)
        if not existing:
            raise RuntimeError(f"Gateway '{name}' not found after ConflictException")
        gw_id  = existing['gatewayId']
        print(f'    Gateway ID  : {gw_id}')
        gw_url = _gw_wait_for_ready(agentcore_ctrl, gw_id)
        print(f'    Gateway URL : {gw_url}')
        return gw_id, gw_url


def _gw_create_target(agentcore_ctrl, gateway_id: str, t: dict,
                       lambda_arn: str) -> None:
    """Register one Lambda target on the gateway. Skips if it already exists."""
    payload = dict(
        gatewayIdentifier=gateway_id,
        name=t['name'],
        description=t['description'],
        targetConfiguration={
            'mcp': {
                'lambda': {
                    'lambdaArn': lambda_arn,
                    'toolSchema': {
                        'inlinePayload': [{
                            'name':        t['tool_name'],
                            'description': t['tool_description'],
                            'inputSchema': {
                                'type': 'object',
                                'properties': {
                                    t['param_name']: {
                                        'type':        'string',
                                        'description': t['param_desc'],
                                    }
                                },
                                'required': [t['param_name']],
                            },
                        }]
                    },
                }
            }
        },
        credentialProviderConfigurations=[
            {'credentialProviderType': 'GATEWAY_IAM_ROLE'}
        ],
    )
    try:
        resp = agentcore_ctrl.create_gateway_target(**payload)
        print(f"    [{resp['status']:12s}] {t['name']} → target {resp['targetId']}")
    except agentcore_ctrl.exceptions.ConflictException:
        print(f"    [already exists] {t['name']} — skipped")


def deploy_agentcore_gateway() -> dict:
    """
    Create an AgentCore Gateway and register the NovaMart tool Lambda targets.

    Optional extension to the in-process @tool functions. Resolve configured
    Lambda functions first; if none exist, skip gateway creation. Otherwise
    create/reuse the gateway and submit its targets. Connecting agents to this
    MCP endpoint requires separate integration; this starter uses in-process tools.

    Requires Lambda tool functions to be deployed via a separate stack.
    Set ORDERS_FUNCTION, POLICY_FUNCTION, CUSTOMERS_FUNCTION in .env.

    Returns:
        A SKIPPED result with a reason, or gateway details and target count.
    """
    targets = [
        {
            'name':             'orders-api',
            'description':      'Look up order details, status, and return eligibility for a customer',
            'function':         _ORDERS_FUNCTION,
            'tool_name':        'check_order_status',
            'tool_description': 'Check order status and return eligibility for a specific order',
            'param_name':       'order_id',
            'param_desc':       'Order ID (e.g. ORD-27176)',
        },
        {
            'name':             'policy-api',
            'description':      'Retrieve return, shipping, and warranty policy text from knowledge bases',
            'function':         _POLICY_FUNCTION,
            'tool_name':        'search_policies',
            'tool_description': 'Search all policy knowledge bases for a customer query',
            'param_name':       'query',
            'param_desc':       'Customer question about returns, shipping, or warranty',
        },
        {
            'name':             'customers-api',
            'description':      'Look up customer tier (Standard or Premium) and account details',
            'function':         _CUSTOMERS_FUNCTION,
            'tool_name':        'get_customer_tier',
            'tool_description': 'Get customer tier and account information by customer ID',
            'param_name':       'customer_id',
            'param_desc':       'Customer ID (e.g. CUST-001)',
        },
    ]

    # Resolve optional Lambda targets before creating any gateway resources.
    available = []
    for target in targets:
        if not target['function']:
            continue
        try:
            available.append((target, _gw_get_function_arn(target['function'])))
        except ClientError as exc:
            if exc.response['Error']['Code'] != 'ResourceNotFoundException':
                raise
            print(f"    [Skipped] {target['name']}: Lambda function not found")

    if not available:
        return {'status': 'SKIPPED', 'reason': 'No configured Lambda tool functions are available.'}

    agentcore_ctrl = boto3.client('bedrock-agentcore-control',
                                   region_name=config.AWS_REGION)

    try:
        gw_uuid = _gw_stack_uuid()
    except Exception:
        gw_uuid = config.PROJECT_NAME

    gw_name = f"novamart-support-{gw_uuid}"
    print(f"  Calling create_gateway (name: {gw_name})...")
    gateway_id, gateway_url = _gw_get_or_create(
        agentcore_ctrl, gw_name, config.AGENTCORE_ROLE_ARN,
        "NovaMart customer support gateway. Provides order lookup, "
        "policy search, and customer tier tools.",
    )

    print(f"\n  Registering {len(available)} Gateway targets...")
    for target, lambda_arn in available:
        _gw_create_target(agentcore_ctrl, gateway_id, target, lambda_arn)

    return {'gateway_id': gateway_id, 'gateway_url': gateway_url,
            'status': 'TARGETS_SUBMITTED', 'target_count': len(available)}



# ═══════════════════════════════════════════════════════
#  RUNTIME INVOCATION
# ═══════════════════════════════════════════════════════

def invoke_agent(session_id: str, customer_id: str, user_message: str) -> dict:
    """
    Invoke the deployed agent via AgentCore Runtime (see run_serve).

    AgentCore requires runtimeSessionId to be at least 33 characters, so the
    short project session id is embedded in a longer, unique runtime session id.
    """
    if not config.AGENTCORE_RUNTIME_ARN:
        raise RuntimeError("AGENTCORE_RUNTIME_ARN is not set - run the deploy command first")

    runtime_session_id = f"{session_id}-{uuid.uuid4().hex}"     # >= 33 chars
    payload = json.dumps({
        'prompt':      user_message,
        'session_id':  session_id,
        'customer_id': customer_id,
    })
    response = agentcore_client.invoke_agent_runtime(
        agentRuntimeArn=config.AGENTCORE_RUNTIME_ARN,
        runtimeSessionId=runtime_session_id,
        contentType='application/json',
        accept='application/json',
        payload=payload,
    )
    body = response['response'].read()
    try:
        return json.loads(body)
    except (TypeError, ValueError):
        return {'result': body.decode('utf-8', errors='replace') if isinstance(body, bytes) else str(body)}


# ═══════════════════════════════════════════════════════
#  DEPLOYMENT ENTRY POINT
# ═══════════════════════════════════════════════════════

def deploy_all():
    """Full deployment pipeline. Run after completing all tasks."""
    print("\n" + "="*60)
    print("  Deploying Enterprise Multi-Agent System")
    print("="*60 + "\n")

    # Fail fast if the AgentCore CLI (used by Steps 3 and 5) is missing.
    import agentcore_cli
    print(f"AgentCore CLI: {agentcore_cli.cli_version()} ({agentcore_cli.cli_path()})\n")

    print("Step 1/6: Building agent graph...")
    inventory_agent     = build_inventory_agent()
    refund_agent        = build_refund_agent()
    policy_agent        = build_policy_agent()
    communication_agent = build_communication_agent()
    orchestrator = build_orchestrator_agent(
        inventory_agent, refund_agent, policy_agent, communication_agent
    )
    print("  All 5 agents initialized\n")

    print("Step 2/6: Creating Bedrock Guardrail...")
    guardrail_id, guardrail_version = create_guardrail()
    print()

    print("Step 3/6: Deploying to AgentCore Runtime...")
    runtime_arn = deploy_to_agentcore_runtime(orchestrator, guardrail_id, guardrail_version)
    print()

    print("Step 4/6: Configuring Memory...")
    memory_arn = configure_memory(runtime_arn)
    print()

    print("Step 5/6: Configuring Observability...")
    configure_observability(runtime_arn)
    print()

    print("Step 6/6: Deploying AgentCore Gateway...")
    try:
        gw = deploy_agentcore_gateway()
        if gw['status'] == 'SKIPPED':
            print(f"  [Skipped] Gateway: {gw['reason']}")
        else:
            print(f"  Gateway URL : {gw['gateway_url']}")
            print("  Lambda targets submitted; connect an MCP client separately to use them.")
    except Exception as e:
        print(f"  [Note] Optional Gateway deployment failed: {e}")
        print(f"  (Deploy Lambda tool functions and set ORDERS_FUNCTION etc. in .env to enable)")
    print()

    print("="*60)
    print("  Deployment Complete!")
    print("="*60)
    print(f"\n  Add these to your .env file:")
    print(f"  AGENTCORE_RUNTIME_ARN={runtime_arn}")
    print(f"  GUARDRAIL_ID={guardrail_id}")
    print(f"  GUARDRAIL_VERSION={guardrail_version}\n")
    print(f"  Then try the deployed runtime:")
    print("  uv run python -m multi_agent_ecommerce_rag.agent_orchestrator invoke "
          "\"What is the return policy for premium customers?\"")
    print(f"  or with the CLI:  agentcore invoke \"What is the return policy for premium customers?\"")
    print(f"  (agentcore status / agentcore logs show the deployed runtime and its logs)\n")
    return runtime_arn, guardrail_id


# ═══════════════════════════════════════════════════════
#  LOCAL TEST SCENARIOS
# ═══════════════════════════════════════════════════════

# Order IDs match infrastructure/seed_data.py.
TEST_CASES = [
    ("CUST-001", "I want to return my wireless headphones from order ORD-27176"),
    ("CUST-002", "What is the return policy for premium customers?"),
    ("CUST-003", "How much would 5 items at $29.99 be with a 10% discount?"),
]

# Test customers shown by the chat command. Data matches seed_data.py.
TEST_CUSTOMERS = [
    ("CUST-001", "Alice Johnson", "Premium",  "ORD-27176", "Wireless Headphones Pro"),
    ("CUST-002", "Bob Smith",     "Standard", "ORD-28001", "Mechanical Keyboard K2"),
    ("CUST-003", "Carol Davis",   "Premium",  "ORD-29001", "Laptop UltraBook 14"),
    ("CUST-004", "David Lee",     "Standard", "ORD-30001", "Phone Case Slim"),
]


def run_test_scenarios() -> None:
    """Run the three scenarios locally; every request is traced to X-Ray."""
    print("Running local agent test...")
    setup_logging(to_cloudwatch=True)
    orchestrator = build_agent_graph()

    for customer_id, query in TEST_CASES:
        session_id = str(uuid.uuid4())[:8]
        print(f"\n{'─'*60}")
        print(f"Session: {session_id} | Customer: {customer_id}")
        print(f"Query: {query}")
        prompt = f"[Session ID: {session_id}] [Customer ID: {customer_id}] {query}"
        with tracer.trace_request(session_id, customer_id, query):
            response = orchestrator(prompt)
        print(f"Response: {response}")
        print_trace_hint()
    flush_logs()


def run_chat() -> None:
    """Interactive terminal chat - educational mode."""
    W = _C.W

    # ── Welcome banner ────────────────────────────────────────────────
    print()
    print(f"  {_C.GRY}{'=' * W}{_C.RESET}")
    print(f"  {_C.ORCH}{_C.BOLD}{'NovaMart -- Multi-Agent Customer Support':^{W}}{_C.RESET}")
    print(f"  {_C.GRY}{'Strands Agents SDK  +  Amazon Bedrock AgentCore':^{W}}{_C.RESET}")
    print(f"  {_C.GRY}{'=' * W}{_C.RESET}")

    # ── Test customers ────────────────────────────────────────────────
    print()
    print(f"  {_C.GRY}{'─' * W}{_C.RESET}")
    print(f"  {_C.BOLD}Test Customers{_C.RESET}")
    print(f"  {_C.GRY}{'─' * W}{_C.RESET}")
    print(f"  {_C.GRY}{'ID':<10}  {'Name':<18}  {'Tier':<10}  {'Order':<12}  Product{_C.RESET}")
    print(f"  {_C.GRY}{'─'*8}  {'─'*16}  {'─'*8}  {'─'*10}  {'─'*20}{_C.RESET}")
    for cid, name, tier, order, product in TEST_CUSTOMERS:
        tier_col = _C.INV if tier == 'Premium' else _C.GRY
        print(f"  {_C.BOLD}{cid}{_C.RESET}  {name:<18}  "
              f"{tier_col}{tier:<10}{_C.RESET}  {order}  {product}")
    print(f"  {_C.GRY}{'─' * W}{_C.RESET}")
    print()

    customer_id = (
        input(f"  Enter Customer ID (default: CUST-001): ").strip()
        or "CUST-001"
    )
    session_id = (
        input(f"  Enter Session ID to resume (blank for new): ").strip()
        or str(uuid.uuid4())[:8]
    )
    print()
    print(f"  {_C.GRY}Session  : {_C.RESET}{_C.BOLD}{session_id}{_C.RESET}")
    print(f"  {_C.GRY}Customer : {_C.RESET}{_C.BOLD}{customer_id}{_C.RESET}")
    print(f"  {_C.GRY}Type a question and press Enter.  Type 'quit' to exit.{_C.RESET}")
    print()

    # ── Build agents and show initialization order.
    print(f"  {_C.GRY}[SYSTEM]  Initializing agent graph...{_C.RESET}")
    setup_logging(to_cloudwatch=True)
    orchestrator = build_agent_graph(verbose=True, session_id=session_id)
    print(f"  {_C.GRY}[SYSTEM]  All 5 agents ready.{_C.RESET}")
    print()

    # ── Conversation loop ─────────────────────────────────────────────
    while True:
        try:
            user_input = input(
                f"  {_C.BOLD}You >{_C.RESET} "
            ).strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n  {_C.GRY}Session ended.{_C.RESET}")
            break

        if not user_input:
            continue
        if user_input.lower() in ('quit', 'exit', 'q'):
            print(f"  {_C.GRY}Session ended.{_C.RESET}")
            break

        prompt  = (f"[Session ID: {session_id}] "
                   f"[Customer ID: {customer_id}] {user_input}")
        t0_turn = time.time()

        # ── Install proxy, run orchestrator (traced), restore stdout ───
        trace.new_turn()
        sys.stdout = _trace_writer
        try:
            with tracer.trace_request(session_id, customer_id, user_input):
                response = orchestrator(prompt)
        finally:
            sys.stdout = _real_stdout   # always restore, even on exception

        elapsed = time.time() - t0_turn

        # ── Resolve the final customer-facing text ────────────────────
        final_state = _read_workflow_state(session_id) or {}
        comm_result = final_state.get('communication_agent', '')
        text = _strip_xml_tags(comm_result or str(response))

        # ── DynamoDB workflow state summary ───────────────────────────
        trace.summary(session_id, elapsed)

        # ── Final customer-facing response ────────────────────────────
        print()
        print(f"  {_C.GRY}{'=' * W}{_C.RESET}")
        print(f"  {_C.COM}{_C.BOLD}AGENT RESPONSE{_C.RESET}")
        print(f"  {_C.GRY}{'=' * W}{_C.RESET}")
        for line in text.splitlines():
            print(f"  {line}")
        print(f"  {_C.GRY}{'=' * W}{_C.RESET}")
        if tracer.last_trace_id:
            print(f"  {_C.GRY}X-Ray trace : {tracer.last_trace_id}"
                  f"{'' if tracer.last_published else '  (not published)'}{_C.RESET}")
        print()
    flush_logs()


def run_invoke(message: str, customer_id: str = "CUST-001") -> None:
    """Send one message to the deployed AgentCore Runtime and print the reply."""
    session_id = str(uuid.uuid4())[:8]
    print(f"Invoking {config.AGENTCORE_RUNTIME_ARN}")
    print(f"Session: {session_id} | Customer: {customer_id}")
    print(f"Query: {message}\n")
    result = invoke_agent(session_id, customer_id, message)
    print(f"Response: {result.get('result', result)}")
    if result.get('trace_id'):
        print(f"X-Ray trace: {result['trace_id']}")


def run_serve() -> None:
    """
    HTTP entry point executed inside Amazon Bedrock AgentCore Runtime.

    BedrockAgentCoreApp (bedrock-agentcore SDK) exposes the contract the
    runtime expects - POST /invocations and GET /ping on port 8080 - and hands
    each request payload to the function decorated with @app.entrypoint.

    Request payload (see invoke_agent):
        {"prompt": "<customer message>", "customer_id": "CUST-001", "session_id": "abc12345"}
    Response:
        {"result": "<final customer-facing text>", "session_id": ..., "trace_id": ...}

    The five-agent graph is built once (first request) and reused. Guardrail,
    tracing and logging are applied exactly as in the local test/chat modes,
    from the runtime's environment variables.
    """
    from bedrock_agentcore import BedrockAgentCoreApp

    os.environ.setdefault('AGENT_RUNTIME_MODE', 'agentcore-runtime')
    if os.environ.get('AGENT_LOG_GROUP') and 'AGENT_LOG_TO_CLOUDWATCH' not in os.environ:
        os.environ['AGENT_LOG_TO_CLOUDWATCH'] = 'true'

    app   = BedrockAgentCoreApp()
    lock  = threading.Lock()
    graph = {}

    def _orchestrator():
        with lock:
            if 'agent' not in graph:
                setup_logging()
                graph['agent'] = build_agent_graph()
        return graph['agent']

    @app.entrypoint
    def invoke(payload, context=None):
        payload     = payload or {}
        prompt      = payload.get('prompt') or payload.get('message') or ''
        customer_id = payload.get('customer_id') or 'CUST-001'
        session_id  = payload.get('session_id') or (
            getattr(context, 'session_id', None) or uuid.uuid4().hex)[:8]
        if not prompt:
            return {'error': "payload must include 'prompt'"}

        enriched = f"[Session ID: {session_id}] [Customer ID: {customer_id}] {prompt}"
        with tracer.trace_request(session_id, customer_id, prompt):
            response = _orchestrator()(enriched)

        state = _read_workflow_state(session_id) or {}
        text  = _strip_xml_tags(state.get('communication_agent', '') or str(response))
        flush_logs()
        return {'result': text, 'session_id': session_id, 'customer_id': customer_id,
                'trace_id': tracer.last_trace_id}

    app.run()


if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else ''

    # Inside the AgentCore Runtime package (marker file next to this script)
    # the entry point is started without arguments -> serve HTTP.
    if not command and os.path.exists(os.path.join(_SRC_DIR, _RUNTIME_MARKER)):
        command = 'serve'

    if command == 'deploy':
        deploy_all()

    elif command == 'serve':
        run_serve()

    elif command == 'test':
        run_test_scenarios()

    elif command == 'chat':
        run_chat()

    elif command == 'invoke':
        if len(sys.argv) < 3:
            print('Usage: uv run python -m multi_agent_ecommerce_rag.agent_orchestrator '
                  'invoke "<message>" [CUSTOMER_ID]')
            sys.exit(1)
        run_invoke(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "CUST-001")

    else:
        print("Usage:")
        command = "uv run python -m multi_agent_ecommerce_rag.agent_orchestrator"
        print(f"  {command} deploy           # Deploy to AgentCore")
        print(f"  {command} test             # Run the 3 test scenarios locally")
        print(f"  {command} chat             # Interactive terminal chat")
        print(f"  {command} invoke \"<msg>\"   # Call the deployed runtime")
        print(f"  {command} serve            # HTTP server (used inside AgentCore Runtime)")