"""Data models for the Personal Digital Twin (PS 1.6)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


ToneType = Literal["concise", "warm_professional", "friendly_casual", "executive"]
UrgencyType = Literal["low", "medium", "high", "critical"]
CategoryType = Literal[
    "routine_query",
    "meeting_request",
    "reschedule_request",
    "high_stakes",
    "unknown_or_spam",
]
ActionStatus = Literal["auto_executed", "pending_approval", "approved", "rejected"]


@dataclass
class DeepWorkBlock:
    """Protected time window where meetings are blocked unless overridden."""

    label: str
    start_time: str  # HH:MM (24h)
    end_time: str  # HH:MM (24h)
    allow_vip_override: bool = False


@dataclass
class ContactRule:
    """Whitelist / priority configuration for a known contact."""

    email: str
    name: str
    priority: int = 3  # 1 (lowest) to 5 (VIP)
    auto_reply_allowed: bool = True
    auto_book_allowed: bool = False


@dataclass
class TwinConfig:
    """User schedule rules, contacts, tone, and guardrail settings (Step 1)."""

    owner_name: str = "Bharath"
    owner_email: str = "bharath@example.com"
    timezone: str = "Asia/Kolkata"
    work_start: str = "09:00"
    work_end: str = "18:00"
    buffer_minutes: int = 15
    default_meeting_minutes: int = 30
    tone: ToneType = "concise"
    deep_work_blocks: list[DeepWorkBlock] = field(
        default_factory=lambda: [
            DeepWorkBlock(
                label="Morning Deep Work",
                start_time="09:30",
                end_time="11:30",
                allow_vip_override=True,
            )
        ]
    )
    priority_contacts: list[ContactRule] = field(default_factory=list)
    allow_auto_reply_unknown_senders: bool = False
    allow_auto_reschedule_low_priority: bool = True
    sensitive_keywords: list[str] = field(
        default_factory=lambda: [
            "contract",
            "invoice",
            "payment",
            "legal",
            "nda",
            "salary",
            "offer",
            "termination",
            "urgent transfer",
            "password",
        ]
    )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TwinConfig:
        blocks = [DeepWorkBlock(**b) for b in data.get("deep_work_blocks", [])]
        contacts = [ContactRule(**c) for c in data.get("priority_contacts", [])]
        return cls(
            owner_name=data.get("owner_name", "Bharath"),
            owner_email=data.get("owner_email", "bharath@example.com"),
            timezone=data.get("timezone", "Asia/Kolkata"),
            work_start=data.get("work_start", "09:00"),
            work_end=data.get("work_end", "18:00"),
            buffer_minutes=int(data.get("buffer_minutes", 15)),
            default_meeting_minutes=int(data.get("default_meeting_minutes", 30)),
            tone=data.get("tone", "concise"),
            deep_work_blocks=blocks,
            priority_contacts=contacts,
            allow_auto_reply_unknown_senders=bool(
                data.get("allow_auto_reply_unknown_senders", False)
            ),
            allow_auto_reschedule_low_priority=bool(
                data.get("allow_auto_reschedule_low_priority", True)
            ),
            sensitive_keywords=list(data.get("sensitive_keywords", [])),
        )


@dataclass
class CalendarEvent:
    """Normalized calendar event shared across Demo and Google Calendar adapters."""

    id: str
    title: str
    start_iso: str  # ISO-8601 local datetime e.g. 2026-12-17T10:00:00
    end_iso: str
    priority: int = 3  # 1 (low) to 5 (critical)
    flexible: bool = False
    attendees: list[str] = field(default_factory=list)
    notes: str = ""
    source: str = "demo"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CalendarEvent:
        return cls(
            id=str(data["id"]),
            title=data["title"],
            start_iso=data["start_iso"],
            end_iso=data["end_iso"],
            priority=int(data.get("priority", 3)),
            flexible=bool(data.get("flexible", False)),
            attendees=list(data.get("attendees", [])),
            notes=data.get("notes", ""),
            source=data.get("source", "demo"),
        )


@dataclass
class IncomingMessage:
    """Incoming email/chat message received by the Digital Twin (Step 2)."""

    id: str
    sender_name: str
    sender_email: str
    subject: str
    body: str
    received_at: str


@dataclass
class TriageResult:
    """AI classification and extracted scheduling parameters (Step 3)."""

    category: CategoryType
    urgency: UrgencyType
    is_sensitive: bool
    summary: str
    requested_start_iso: str | None = None
    duration_minutes: int = 30
    confidence: float = 0.85
    reasoning: str = ""
    classifier_source: str = "heuristic"


@dataclass
class CalendarProposal:
    """Outcome of calendar rule checking & conflict negotiation (Steps 4-5)."""

    action_type: Literal["none", "book_requested", "book_alternative", "reschedule_and_book"]
    proposed_start_iso: str | None = None
    proposed_end_iso: str | None = None
    conflicts: list[str] = field(default_factory=list)
    bumped_event_id: str | None = None
    bumped_event_title: str | None = None
    bumped_new_start_iso: str | None = None
    bumped_new_end_iso: str | None = None
    explanation: str = ""


@dataclass
class GuardrailOutcome:
    """Result of applying sender whitelists & action safety rules (Step 6)."""

    allowed_auto_execute: bool
    requires_approval: bool
    matched_rules: list[str] = field(default_factory=list)
    block_reasons: list[str] = field(default_factory=list)


@dataclass
class TwinActionPlan:
    """Complete decision package ready for auto-execution or approval (Steps 5-7)."""

    plan_id: str
    message: IncomingMessage
    triage: TriageResult
    calendar_proposal: CalendarProposal
    guardrail: GuardrailOutcome
    draft_reply: str
    status: ActionStatus
    created_at: str


@dataclass
class AuditEntry:
    """Immutable audit log record for every triage/reply/calendar action (Step 8)."""

    id: str
    timestamp: str
    plan_id: str
    sender_email: str
    subject: str
    category: str
    urgency: str
    action_taken: str
    status: str
    reason: str
    calendar_diff: str = ""
    reply_text: str = ""
