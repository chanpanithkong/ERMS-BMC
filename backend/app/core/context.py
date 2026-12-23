"""Per-request values that services need without passing the Request around."""
from contextvars import ContextVar

correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)
client_ip: ContextVar[str | None] = ContextVar("client_ip", default=None)
user_agent: ContextVar[str | None] = ContextVar("user_agent", default=None)
endpoint: ContextVar[str | None] = ContextVar("endpoint", default=None)
