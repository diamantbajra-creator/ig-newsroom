"""Shadow-mode dispatch policy. No network, model calls, or publishing."""
from dataclasses import dataclass
from enum import Enum


class Capacity(str, Enum):
    READY = "ready"  # vetted included allowance AND extra billing off
    HELD = "held"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Event:
    event_id: str
    priority: str  # breaking, normal, review, risk
    status: str = "queued"
    verified: bool = False
    lease_active: bool = False
    last_provider: str = ""
    retry_safe: bool = False


@dataclass(frozen=True)
class Decision:
    action: str
    provider: str = ""
    reason: str = ""
    idempotency_key: str = ""


def decide(event: Event, claude: Capacity, chatgpt: Capacity) -> Decision:
    """Suggest at most one owner; never assume that an unknown outcome is retryable."""
    if not event.event_id or not event.event_id.strip():
        return Decision("hold", reason="invalid_event")
    if event.status in {"published", "scheduled", "draft_ready", "skipped", "expired"}:
        return Decision("noop", reason="already_resolved")
    if event.lease_active or event.status in {"processing", "dispatched", "uncertain"}:
        return Decision("reconcile", reason="existing_assignment")
    if event.priority == "risk":
        return Decision("alert", reason="account_safety")
    if event.priority == "review":
        return Decision("review", reason="manual_editorial_approval")
    if not event.verified:
        return Decision("verify", reason="source_not_verified")
    if event.priority not in {"breaking", "normal"}:
        return Decision("hold", reason="unknown_priority")
    if event.status == "failed" and not event.retry_safe:
        return Decision("reconcile", reason="failure_not_proven_safe")
    if event.status not in {"queued", "failed"}:
        return Decision("hold", reason="unknown_status")
    candidates = ("chatgpt", "claude") if event.priority == "breaking" else ("claude", "chatgpt")
    capacities = {"claude": claude, "chatgpt": chatgpt}
    for provider in candidates:
        if provider == event.last_provider and event.status == "failed":
            continue
        if capacities[provider] is Capacity.READY:
            return Decision("propose", provider, "shadow_only", f"newsroom:{event.event_id}")
    return Decision("alert_hold" if event.priority == "breaking" else "hold", reason="no_verified_capacity")
