"""DynamoDB-backed Strands SessionRepository for persistent conversation memory.

Single-table key layout (default table: ``agent-sessions``):
    pk = SESSION#<session_id>
    sk = META                      -> Session metadata
    sk = AGENT#<agent_id>          -> SessionAgent state
    sk = MSG#<agent_id>#<00000001> -> Ordered SessionMessage

Design reference:
    AWS Database Blog — Introducing strands-dynamodb-storage: Durable agent
    storage for the Strands Agents SDK:
    https://aws.amazon.com/blogs/database/introducing-strands-dynamodb-storage-durable-agent-storage-for-the-strands-agents-sdk/
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from dotenv import load_dotenv
from strands.session import RepositorySessionManager, SessionRepository
from strands.types.exceptions import SessionException
from strands.types.session import Session, SessionAgent, SessionMessage

load_dotenv()

DEFAULT_SESSIONS_TABLE = os.getenv("AGENT_SESSIONS_TABLE", "agent-sessions")
DEFAULT_AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
DEFAULT_SESSION_TTL_SECONDS = int(
    os.getenv("AGENT_SESSION_TTL_SECONDS", str(7 * 24 * 60 * 60))
)


class DynamoDbSessionStorage(SessionRepository):
    """Strands ``SessionRepository`` backed by a single DynamoDB table."""

    def __init__(
        self,
        table_name: str = DEFAULT_SESSIONS_TABLE,
        region_name: str = DEFAULT_AWS_REGION,
        ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS,
        table: Any | None = None,
    ) -> None:
        if not table_name:
            raise ValueError("table_name must not be empty.")
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be at least 1.")

        self.table_name = table_name
        self.region_name = region_name
        self.ttl_seconds = ttl_seconds
        self._table = table or boto3.resource(
            "dynamodb", region_name=region_name
        ).Table(table_name)

    def _put(
        self,
        session_id: str,
        sk: str,
        entity_type: str,
        data: dict[str, Any],
        *,
        if_not_exists: bool = False,
    ) -> None:
        kwargs: dict[str, Any] = {
            "Item": {
                "pk": f"SESSION#{session_id}",
                "sk": sk,
                "entity_type": entity_type,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "ttl": int(time.time()) + self.ttl_seconds,
                "payload": json.dumps(data, default=str),
            }
        }
        if if_not_exists:
            kwargs["ConditionExpression"] = "attribute_not_exists(pk)"
        try:
            self._table.put_item(**kwargs)
        except ClientError as exc:
            raise SessionException(f"DynamoDB write failed ({sk}): {exc}") from exc

    def _get(self, session_id: str, sk: str) -> dict[str, Any] | None:
        try:
            item = self._table.get_item(
                Key={"pk": f"SESSION#{session_id}", "sk": sk}
            ).get("Item")
        except ClientError as exc:
            raise SessionException(f"DynamoDB read failed ({sk}): {exc}") from exc
        return json.loads(item["payload"]) if item else None

    # ── Sessions ──────────────────────────────────────────────────────────────

    def create_session(self, session: Session, **kwargs: Any) -> Session:
        self._put(
            session.session_id, "META", "SESSION", session.to_dict(), if_not_exists=True
        )
        return session

    def read_session(self, session_id: str, **kwargs: Any) -> Session | None:
        data = self._get(session_id, "META")
        return Session.from_dict(data) if data is not None else None

    # ── Agents ────────────────────────────────────────────────────────────────

    def create_agent(
        self, session_id: str, session_agent: SessionAgent, **kwargs: Any
    ) -> None:
        self._put(
            session_id, f"AGENT#{session_agent.agent_id}", "AGENT", session_agent.to_dict()
        )

    def read_agent(
        self, session_id: str, agent_id: str, **kwargs: Any
    ) -> SessionAgent | None:
        data = self._get(session_id, f"AGENT#{agent_id}")
        return SessionAgent.from_dict(data) if data is not None else None

    def update_agent(
        self, session_id: str, session_agent: SessionAgent, **kwargs: Any
    ) -> None:
        existing = self.read_agent(session_id, session_agent.agent_id)
        if existing is None:
            raise SessionException(f"Agent {session_agent.agent_id} not found.")
        session_agent.created_at = existing.created_at
        session_agent.updated_at = datetime.now(timezone.utc).isoformat()
        self.create_agent(session_id, session_agent)

    # ── Messages ──────────────────────────────────────────────────────────────

    def create_message(
        self, session_id: str, agent_id: str, session_message: SessionMessage, **kwargs: Any
    ) -> None:
        sk = f"MSG#{agent_id}#{int(session_message.message_id):08d}"
        self._put(session_id, sk, "MESSAGE", session_message.to_dict())

    def read_message(
        self, session_id: str, agent_id: str, message_id: int, **kwargs: Any
    ) -> SessionMessage | None:
        data = self._get(session_id, f"MSG#{agent_id}#{int(message_id):08d}")
        return SessionMessage.from_dict(data) if data is not None else None

    def update_message(
        self, session_id: str, agent_id: str, session_message: SessionMessage, **kwargs: Any
    ) -> None:
        existing = self.read_message(session_id, agent_id, session_message.message_id)
        if existing is None:
            raise SessionException(f"Message {session_message.message_id} not found.")
        session_message.created_at = existing.created_at
        session_message.updated_at = datetime.now(timezone.utc).isoformat()
        self.create_message(session_id, agent_id, session_message)

    def list_messages(
        self,
        session_id: str,
        agent_id: str,
        limit: int | None = None,
        offset: int = 0,
        **kwargs: Any,
    ) -> list[SessionMessage]:
        items: list[dict[str, Any]] = []
        query_kwargs: dict[str, Any] = {
            "KeyConditionExpression": Key("pk").eq(f"SESSION#{session_id}")
            & Key("sk").begins_with(f"MSG#{agent_id}#"),
            "ScanIndexForward": True,
        }
        try:
            while True:
                resp = self._table.query(**query_kwargs)
                items.extend(resp.get("Items", []))
                if "LastEvaluatedKey" not in resp:
                    break
                query_kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        except ClientError as exc:
            raise SessionException(f"DynamoDB query failed: {exc}") from exc

        sliced = items[offset : offset + limit] if limit is not None else items[offset:]
        return [SessionMessage.from_dict(json.loads(i["payload"])) for i in sliced]


def build_dynamodb_session_manager(
    session_id: str,
    table_name: str = DEFAULT_SESSIONS_TABLE,
    region_name: str = DEFAULT_AWS_REGION,
    ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS,
    table: Any | None = None,
) -> RepositorySessionManager:
    """Create a Strands ``RepositorySessionManager`` backed by DynamoDB."""
    repo = DynamoDbSessionStorage(
        table_name=table_name,
        region_name=region_name,
        ttl_seconds=ttl_seconds,
        table=table,
    )
    return RepositorySessionManager(session_id=session_id, session_repository=repo)
