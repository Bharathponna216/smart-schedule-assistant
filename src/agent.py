"""End-to-end Digital Twin orchestrator tying Steps 1 through 8 together."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Any

from src.ai_triage import draft_reply, triage_message
from src.calendar_service import CalendarAdapter, default_window_bounds
from src.guardrails import evaluate_guardrails, find_contact_rule
from src.models import (
    AuditEntry,
    CalendarEvent,
    CalendarProposal,
    GuardrailOutcome,
    IncomingMessage,
    TriageResult,
    TwinActionPlan,
    TwinConfig,
)
from src.negotiation import negotiate_calendar_slot
from src.storage import TwinStorage


def _plan_to_dict(plan: TwinActionPlan) -> dict[str, Any]:
    return asdict(plan)


def _plan_from_dict(data: dict[str, Any]) -> TwinActionPlan:
    return TwinActionPlan(
        plan_id=data["plan_id"],
        message=IncomingMessage(**data["message"]),
        triage=TriageResult(**data["triage"]),
        calendar_proposal=CalendarProposal(**data["calendar_proposal"]),
        guardrail=GuardrailOutcome(**data["guardrail"]),
        draft_reply=data["draft_reply"],
        status=data["status"],
        created_at=data["created_at"],
    )


def _execute_calendar_changes(
    plan: TwinActionPlan,
    calendar: CalendarAdapter,
) -> str:
    """Apply booked/rescheduled events to the calendar adapter and return a diff summary."""
    prop = plan.calendar_proposal
    diffs: list[str] = []

    if (
        prop.action_type == "reschedule_and_book"
        and prop.bumped_event_id
        and prop.bumped_new_start_iso
        and prop.bumped_new_end_iso
    ):
        calendar.reschedule_event(
            prop.bumped_event_id,
            prop.bumped_new_start_iso,
            prop.bumped_new_end_iso,
        )
        diffs.append(
            f"Moved '{prop.bumped_event_title}' -> {prop.bumped_new_start_iso}..{prop.bumped_new_end_iso[11:16]}"
        )

    if (
        prop.action_type in ("book_requested", "reschedule_and_book")
        and prop.proposed_start_iso
        and prop.proposed_end_iso
    ):
        new_event = CalendarEvent(
            id="",
            title=f"Meeting: {plan.message.sender_name} ({plan.message.subject})",
            start_iso=prop.proposed_start_iso,
            end_iso=prop.proposed_end_iso,
            priority=4,
            flexible=False,
            attendees=[plan.message.sender_email],
            notes=f"Auto-scheduled by Personal Digital Twin from plan {plan.plan_id}",
        )
        created = calendar.create_event(new_event)
        diffs.append(
            f"Booked '{created.title}' @ {created.start_iso}..{created.end_iso[11:16]}"
        )

    elif prop.action_type == "book_alternative" and prop.proposed_start_iso:
        diffs.append(
            f"Proposed alternative slot {prop.proposed_start_iso}..{(prop.proposed_end_iso or '')[11:16]} (awaiting invitee confirmation)"
        )

    return " | ".join(diffs) if diffs else "No calendar change"


def process_incoming_message(
    message: IncomingMessage,
    config: TwinConfig,
    calendar: CalendarAdapter,
    storage: TwinStorage,
    reference_now: datetime | None = None,
) -> TwinActionPlan:
    """Run Steps 2-8 for an incoming message."""
    now = reference_now or datetime.now()
    triage = triage_message(message, config, reference_now=now)

    contact = find_contact_rule(message.sender_email, config)
    sender_priority = contact.priority if contact else 1

    if triage.category in ("meeting_request", "reschedule_request") and not triage.is_sensitive:
        win_start, win_end = default_window_bounds(now, days=5)
        events = calendar.list_events(win_start, win_end)
        proposal = negotiate_calendar_slot(
            requested_start_iso=triage.requested_start_iso,
            duration_minutes=triage.duration_minutes,
            events=events,
            config=config,
            sender_priority=sender_priority,
            reference_now=now,
        )
    else:
        proposal = CalendarProposal(
            action_type="none",
            explanation="No calendar negotiation needed for this message category.",
        )

    guardrail = evaluate_guardrails(message, triage, proposal, config)
    reply_text = draft_reply(message, triage, proposal, config)

    plan_id = f"plan-{uuid.uuid4().hex[:8]}"
    status = "auto_executed" if guardrail.allowed_auto_execute else "pending_approval"

    plan = TwinActionPlan(
        plan_id=plan_id,
        message=message,
        triage=triage,
        calendar_proposal=proposal,
        guardrail=guardrail,
        draft_reply=reply_text,
        status=status,
        created_at=now.strftime("%Y-%m-%dT%H:%M:%S"),
    )

    if guardrail.allowed_auto_execute:
        cal_diff = _execute_calendar_changes(plan, calendar)
        action_taken = f"Auto-replied ({config.tone}) + {proposal.action_type}"
        reason = "; ".join(guardrail.matched_rules) + f" | {proposal.explanation}"
    else:
        cal_diff = "Held by guardrails (no calendar write yet)"
        action_taken = "Flagged for owner approval"
        reason = "; ".join(guardrail.block_reasons)
        plans = storage.load_plans()
        plans.insert(0, _plan_to_dict(plan))
        storage.save_plans(plans)

    storage.append_audit(
        AuditEntry(
            id=f"aud-{uuid.uuid4().hex[:8]}",
            timestamp=datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            plan_id=plan.plan_id,
            sender_email=message.sender_email,
            subject=message.subject,
            category=triage.category,
            urgency=triage.urgency,
            action_taken=action_taken,
            status=plan.status,
            reason=reason,
            calendar_diff=cal_diff,
            reply_text=reply_text,
        )
    )
    return plan


def list_pending_plans(storage: TwinStorage) -> list[TwinActionPlan]:
    return [
        _plan_from_dict(p)
        for p in storage.load_plans()
        if p.get("status") == "pending_approval"
    ]


def resolve_pending_plan(
    plan_id: str,
    approve: bool,
    edited_reply: str | None,
    config: TwinConfig,
    calendar: CalendarAdapter,
    storage: TwinStorage,
) -> TwinActionPlan | None:
    """Approve or reject a pending action from the Guardrail Queue (Step 7 & 8)."""
    raw_plans = storage.load_plans()
    target_plan: TwinActionPlan | None = None

    for item in raw_plans:
        if item.get("plan_id") == plan_id:
            target_plan = _plan_from_dict(item)
            if edited_reply is not None:
                target_plan.draft_reply = edited_reply
            target_plan.status = "approved" if approve else "rejected"
            item.update(_plan_to_dict(target_plan))
            break

    if not target_plan:
        return None

    storage.save_plans(raw_plans)

    if approve:
        cal_diff = _execute_calendar_changes(target_plan, calendar)
        action_taken = f"Owner approved: sent reply + {target_plan.calendar_proposal.action_type}"
        reason = "Approved manually via Guardrail Queue"
    else:
        cal_diff = "Rejected by owner (no changes applied)"
        action_taken = "Owner rejected proposed action"
        reason = "Rejected manually via Guardrail Queue"

    storage.append_audit(
        AuditEntry(
            id=f"aud-{uuid.uuid4().hex[:8]}",
            timestamp=datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            plan_id=target_plan.plan_id,
            sender_email=target_plan.message.sender_email,
            subject=target_plan.message.subject,
            category=target_plan.triage.category,
            urgency=target_plan.triage.urgency,
            action_taken=action_taken,
            status=target_plan.status,
            reason=reason,
            calendar_diff=cal_diff,
            reply_text=target_plan.draft_reply,
        )
    )
    return target_plan
