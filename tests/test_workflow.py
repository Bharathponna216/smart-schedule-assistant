"""End-to-end tests for PS 1.6 Personal Digital Twin workflow."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src.agent import list_pending_plans, process_incoming_message, resolve_pending_plan
from src.calendar_service import DemoCalendarAdapter, default_window_bounds
from src.models import IncomingMessage
from src.sample_data import default_demo_config, default_demo_events
from src.storage import TwinStorage


def _setup_env(tmp_path: Path):
    anchor = datetime(2026, 12, 17, 8, 30, 0)
    storage = TwinStorage(data_dir=tmp_path)
    config = default_demo_config()
    storage.save_config(config)
    storage.save_demo_events(default_demo_events(anchor))
    calendar = DemoCalendarAdapter(storage, lambda: default_demo_events(anchor))
    return anchor, storage, config, calendar


def test_routine_query_auto_executes(tmp_path: Path):
    anchor, storage, config, calendar = _setup_env(tmp_path)
    msg = IncomingMessage(
        id="m1",
        sender_name="Priya",
        sender_email="priya.team@woxsen-demo.in",
        subject="Status check on API docs",
        body="Hey, did you share the API docs link yet?",
        received_at=anchor.isoformat(),
    )
    plan = process_incoming_message(msg, config, calendar, storage, reference_now=anchor)
    assert plan.triage.category == "routine_query"
    assert plan.guardrail.allowed_auto_execute is True
    assert plan.status == "auto_executed"
    assert len(storage.list_audit()) == 1


def test_vip_conflict_reschedules_lower_priority_task(tmp_path: Path):
    anchor, storage, config, calendar = _setup_env(tmp_path)
    msg = IncomingMessage(
        id="m2",
        sender_name="Ananya Rao",
        sender_email="ananya@sequoiacap-demo.com",
        subject="Investor sync",
        body="Can we meet on 2026-12-17T14:30:00 for 30 minutes?",
        received_at=anchor.isoformat(),
    )
    plan = process_incoming_message(msg, config, calendar, storage, reference_now=anchor)
    assert plan.triage.category == "meeting_request"
    assert plan.calendar_proposal.action_type == "reschedule_and_book"
    assert plan.calendar_proposal.bumped_event_id == "evt-cleanup"
    assert plan.status == "auto_executed"

    events = calendar.list_events(*default_window_bounds(anchor, days=2))
    bumped = next(e for e in events if e.id == "evt-cleanup")
    assert bumped.start_iso != "2026-12-17T14:30:00"
    assert any("Ananya Rao" in e.title for e in events)


def test_deep_work_clash_proposes_alternative_and_respects_guardrail(tmp_path: Path):
    anchor, storage, config, calendar = _setup_env(tmp_path)
    msg = IncomingMessage(
        id="m3",
        sender_name="Alex",
        sender_email="alex.vendor@saas-demo.io",
        subject="Onboarding call",
        body="Let's schedule a 30 min call at 2026-12-17T10:00:00.",
        received_at=anchor.isoformat(),
    )
    plan = process_incoming_message(msg, config, calendar, storage, reference_now=anchor)
    assert plan.calendar_proposal.action_type == "book_alternative"
    assert plan.calendar_proposal.proposed_start_iso is not None
    # Alex has auto_book_allowed=False, so guardrail must pause for approval
    assert plan.guardrail.requires_approval is True
    assert plan.status == "pending_approval"


def test_high_stakes_held_and_approved_via_queue(tmp_path: Path):
    anchor, storage, config, calendar = _setup_env(tmp_path)
    msg = IncomingMessage(
        id="m4",
        sender_name="Rohan Kapoor",
        sender_email="rohan.legal@external-counsel.com",
        subject="Urgent NDA & Contract",
        body="Please confirm the equity contract and invoice payment today.",
        received_at=anchor.isoformat(),
    )
    plan = process_incoming_message(msg, config, calendar, storage, reference_now=anchor)
    assert plan.triage.is_sensitive is True
    assert plan.status == "pending_approval"
    assert len(list_pending_plans(storage)) == 1

    resolved = resolve_pending_plan(
        plan.plan_id,
        approve=True,
        edited_reply="Reviewed and confirmed — forwarding signed copy.",
        config=config,
        calendar=calendar,
        storage=storage,
    )
    assert resolved is not None
    assert resolved.status == "approved"
    assert len(list_pending_plans(storage)) == 0
    assert len(storage.list_audit()) == 2
