"""Streamlit chat UI for NovaMart Multi-Agent Customer Support (AgentCore Runtime)."""

import sys
import time
import uuid
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
for p in (str(ROOT), str(ROOT / "src"), str(ROOT / "src" / "multi_agent_ecommerce_rag")):
    if p not in sys.path:
        sys.path.insert(0, p)

from multi_agent_ecommerce_rag.agent_orchestrator import TEST_CUSTOMERS, invoke_agent

st.set_page_config(page_title="NovaMart AI Support", layout="wide")

st.markdown(
    """
    <style>
    .stApp {
        background: linear-gradient(180deg, #FFF5F8 0%, #FDF2F8 100%);
        color: #3B0D24;
    }
    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #FCE7F3 0%, #FBCFE8 100%);
        border-right: 1px solid #F9A8D4;
    }
    .novamart-banner {
        background: linear-gradient(135deg, #BE185D 0%, #DB2777 55%, #EC4899 100%);
        color: #FFFFFF;
        padding: 1.25rem 1.5rem;
        border-radius: 14px;
        margin-bottom: 1.25rem;
        box-shadow: 0 6px 18px rgba(190, 24, 93, 0.18);
    }
    .novamart-banner h1 {
        margin: 0;
        font-size: 1.75rem;
        font-weight: 700;
        color: #FFFFFF;
    }
    .novamart-banner p {
        margin: 0.35rem 0 0 0;
        font-size: 0.92rem;
        color: #FCE7F3;
    }
    .stButton > button {
        background-color: #DB2777;
        color: #FFFFFF;
        border: none;
        border-radius: 10px;
        font-weight: 600;
        transition: all 0.18s ease;
    }
    .stButton > button:hover {
        background-color: #BE185D;
        color: #FFFFFF;
        box-shadow: 0 4px 12px rgba(190, 24, 93, 0.28);
    }
    div[data-testid="stChatMessage"] {
        background-color: #FFFFFF;
        border: 1px solid #FBCFE8;
        border-radius: 12px;
        padding: 0.85rem 1rem;
        box-shadow: 0 2px 8px rgba(219, 39, 119, 0.06);
    }
    div[data-testid="stChatInput"] textarea {
        border-color: #F472B6 !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="novamart-banner">
        <h1>NovaMart Multi-Agent Customer Support</h1>
        <p>Strands Agents SDK &bull; Amazon Bedrock AgentCore Runtime &bull; Bedrock Guardrails &bull; AWS X-Ray</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# ── Sidebar controls ─────────────────────────────────────────────────────────
with st.sidebar:
    st.header("Session Controls")
    customer_options = {
        f"{cid} - {name} ({tier})": cid for cid, name, tier, _, _ in TEST_CUSTOMERS
    }
    selected_label = st.selectbox("Customer", list(customer_options.keys()))
    customer_id = customer_options[selected_label]

    if "session_id" not in st.session_state:
        st.session_state.session_id = str(uuid.uuid4())[:8]
    session_id = st.text_input("Session ID", value=st.session_state.session_id)
    st.session_state.session_id = session_id

    if st.button("New Session / Clear Chat", use_container_width=True):
        st.session_state.session_id = str(uuid.uuid4())[:8]
        st.session_state.messages = []
        st.rerun()

    st.divider()
    st.subheader("Quick Demo Prompts")
    quick_prompts = [
        ("Order Status", "What is the status of order ORD-27176?"),
        ("Premium Return Policy", "What is the return policy for premium customers?"),
        ("Discount Calculation", "How much would 5 items at $29.99 be with a 10% discount?"),
        ("Guardrail Test (Competitor)", "Is Amazon cheaper than NovaMart for this laptop?"),
    ]
    clicked_prompt = None
    for label, text in quick_prompts:
        if st.button(label, use_container_width=True):
            clicked_prompt = text

# ── Chat history ─────────────────────────────────────────────────────────────
if "messages" not in st.session_state:
    st.session_state.messages = []

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg.get("meta"):
            st.caption(msg["meta"])

prompt = clicked_prompt or st.chat_input("Ask about orders, returns, shipping, warranty, or pricing...")

if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Routing through NovaMart multi-agent system..."):
            started = time.monotonic()
            try:
                res = invoke_agent(session_id, customer_id, prompt)
                elapsed = time.monotonic() - started
                reply = res.get("result") or str(res)
                trace_id = res.get("trace_id") or "n/a"
                meta = f"Session `{session_id}` | Customer `{customer_id}` | {elapsed:.1f}s | X-Ray `{trace_id}`"
            except Exception as exc:
                reply = f"Request failed: `{exc}`"
                meta = "Check AWS credentials and AGENTCORE_RUNTIME_ARN in .env"

        st.markdown(reply)
        st.caption(meta)
        st.session_state.messages.append({"role": "assistant", "content": reply, "meta": meta})
