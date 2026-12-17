"""Realistic demo configuration, calendar events, and sample scenarios."""

from __future__ import annotations

from datetime import datetime, timedelta

from src.models import (
    CalendarEvent,
    ContactRule,
    DeepWorkBlock,
    IncomingMessage,
    TwinConfig,
)


def default_demo_config() -> TwinConfig:
    return TwinConfig(
        owner_name="Bharath",
        owner_email="bharath@woxsen-demo.in",
        timezone="Asia/Kolkata",
        work_start="09:00",
        work_end="18:00",
        buffer_minutes=15,
        default_meeting_minutes=30,
        tone="concise",
        deep_work_blocks=[
            DeepWorkBlock(
                label="Morning Deep Work",
                start_time="09:30",
                end_time="11:30",
                allow_vip_override=True,
            ),
            DeepWorkBlock(
                label="Lunch Break",
                start_time="13:00",
                end_time="14:00",
                allow_vip_override=False,
            ),
        ],
        priority_contacts=[
            ContactRule(
                email="ananya@sequoiacap-demo.com",
                name="Ananya Rao (VIP Investor)",
                priority=5,
                auto_reply_allowed=True,
                auto_book_allowed=True,
            ),
            ContactRule(
                email="priya.team@woxsen-demo.in",
                name="Priya (Team Lead)",
                priority=4,
                auto_reply_allowed=True,
                auto_book_allowed=True,
            ),
            ContactRule(
                email="alex.vendor@saas-demo.io",
                name="Alex (Routine Contact)",
                priority=2,
                auto_reply_allowed=True,
                auto_book_allowed=False,
            ),
        ],
        allow_auto_reply_unknown_senders=False,
        allow_auto_reschedule_low_priority=True,
    )


def default_demo_events(anchor_date: datetime | None = None) -> list[CalendarEvent]:
    day = (anchor_date or datetime.now()).strftime("%Y-%m-%d")
    tomorrow = ((anchor_date or datetime.now()) + timedelta(days=1)).strftime("%Y-%m-%d")
    return [
        CalendarEvent(
            id="evt-standup",
            title="Daily Engineering Standup",
            start_iso=f"{day}T09:00:00",
            end_iso=f"{day}T09:30:00",
            priority=4,
            flexible=False,
            attendees=["priya.team@woxsen-demo.in"],
            notes="Core team sync",
        ),
        CalendarEvent(
            id="evt-cleanup",
            title="Backlog Grooming & Docs (Flexible)",
            start_iso=f"{day}T14:30:00",
            end_iso=f"{day}T15:30:00",
            priority=2,
            flexible=True,
            notes="Can be moved if a higher-priority meeting arrives [flexible]",
        ),
        CalendarEvent(
            id="evt-mentor",
            title="Hackathon Mentor Office Hours",
            start_iso=f"{day}T16:00:00",
            end_iso=f"{day}T17:00:00",
            priority=4,
            flexible=False,
            notes="Fixed external mentor session",
        ),
        CalendarEvent(
            id="evt-prep",
            title="Demo Deck Polish (Flexible)",
            start_iso=f"{tomorrow}T11:45:00",
            end_iso=f"{tomorrow}T12:30:00",
            priority=1,
            flexible=True,
            notes="Flexible internal prep [flexible]",
        ),
    ]


def get_sample_messages(anchor_date: datetime | None = None) -> dict[str, IncomingMessage]:
    day = (anchor_date or datetime.now()).strftime("%Y-%m-%d")
    now_iso = (anchor_date or datetime.now()).strftime("%Y-%m-%dT%H:%M:%S")
    return {
        "1. Routine Query (Auto-Reply)": IncomingMessage(
            id="msg-routine-1",
            sender_name="Priya (Team Lead)",
            sender_email="priya.team@woxsen-demo.in",
            subject="Quick check: status of API docs?",
            body="Hey Bharath, just checking if you already shared the API docs link with the frontend team or if you need anything before standup.",
            received_at=now_iso,
        ),
        "2. VIP Conflict -> Reschedule Lower-Priority Task": IncomingMessage(
            id="msg-vip-bump",
            sender_name="Ananya Rao (VIP Investor)",
            sender_email="ananya@sequoiacap-demo.com",
            subject="Seed deck walkthrough today?",
            body=f"Hi Bharath, I have a sudden gap today at 14:30 ({day}T14:30:00) for 30 minutes to review your live prototype. Can we lock that in?",
            received_at=now_iso,
        ),
        "3. Deep-Work Clash -> Propose Alternative Slot": IncomingMessage(
            id="msg-deepwork-clash",
            sender_name="Alex (Routine Contact)",
            sender_email="alex.vendor@saas-demo.io",
            subject="Product walkthrough call",
            body=f"Hi Bharath, would love to schedule a 30-min call today at 10:00 ({day}T10:00:00) to discuss onboarding.",
            received_at=now_iso,
        ),
        "4. High-Stakes / Unknown Sender -> Guardrail Hold": IncomingMessage(
            id="msg-high-stakes",
            sender_name="Rohan Kapoor",
            sender_email="rohan.legal@external-counsel.com",
            subject="Urgent NDA & Equity Contract Signature",
            body="Please review and confirm the attached equity contract terms and invoice payment schedule before 5 PM today.",
            received_at=now_iso,
        ),
    }
