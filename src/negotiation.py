"""Rule-based calendar negotiation engine (Steps 4 and 5)."""

from __future__ import annotations

from datetime import datetime, timedelta

from src.calendar_service import parse_local_hhmm
from src.models import CalendarEvent, CalendarProposal, TwinConfig


def _overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    return a_start < b_end and b_start < a_end


def evaluate_slot(
    candidate_start: datetime,
    candidate_end: datetime,
    events: list[CalendarEvent],
    config: TwinConfig,
    sender_priority: int,
    ignore_event_ids: set[str] | None = None,
) -> tuple[list[str], list[CalendarEvent]]:
    """Return (hard_block_reasons, conflicting_events) for a candidate time slot."""
    ignore_ids = ignore_event_ids or set()
    hard_blocks: list[str] = []
    conflicting_events: list[CalendarEvent] = []

    work_start = parse_local_hhmm(candidate_start, config.work_start)
    work_end = parse_local_hhmm(candidate_start, config.work_end)
    if candidate_start < work_start or candidate_end > work_end:
        hard_blocks.append(
            f"Outside preferred meeting hours ({config.work_start}–{config.work_end})"
        )

    for block in config.deep_work_blocks:
        b_start = parse_local_hhmm(candidate_start, block.start_time)
        b_end = parse_local_hhmm(candidate_start, block.end_time)
        if _overlaps(candidate_start, candidate_end, b_start, b_end):
            can_override = block.allow_vip_override and sender_priority >= 5
            if not can_override:
                hard_blocks.append(
                    f"Protected deep-work block '{block.label}' ({block.start_time}–{block.end_time})"
                )

    buffer_delta = timedelta(minutes=config.buffer_minutes)
    for ev in events:
        if ev.id in ignore_ids:
            continue
        ev_start = datetime.fromisoformat(ev.start_iso) - buffer_delta
        ev_end = datetime.fromisoformat(ev.end_iso) + buffer_delta
        if _overlaps(candidate_start, candidate_end, ev_start, ev_end):
            conflicting_events.append(ev)

    return hard_blocks, conflicting_events


def find_next_available_slot(
    search_from: datetime,
    duration_minutes: int,
    events: list[CalendarEvent],
    config: TwinConfig,
    sender_priority: int = 3,
    ignore_event_ids: set[str] | None = None,
    days_ahead: int = 4,
) -> tuple[datetime, datetime] | None:
    """Scan forward in 15-minute increments for the earliest compliant slot."""
    duration = timedelta(minutes=duration_minutes)
    # Snap search_from up to the next 15-minute boundary
    minute_mod = search_from.minute % 15
    if minute_mod != 0 or search_from.second != 0:
        cursor = search_from.replace(second=0, microsecond=0) + timedelta(
            minutes=(15 - minute_mod)
        )
    else:
        cursor = search_from.replace(second=0, microsecond=0)

    end_horizon = cursor.replace(hour=0, minute=0) + timedelta(days=days_ahead)
    while cursor < end_horizon:
        work_start = parse_local_hhmm(cursor, config.work_start)
        work_end = parse_local_hhmm(cursor, config.work_end)
        if cursor < work_start:
            cursor = work_start
        candidate_end = cursor + duration
        if candidate_end > work_end:
            cursor = (cursor + timedelta(days=1)).replace(hour=0, minute=0)
            cursor = parse_local_hhmm(cursor, config.work_start)
            continue

        hard_blocks, conflicts = evaluate_slot(
            cursor,
            candidate_end,
            events,
            config,
            sender_priority=sender_priority,
            ignore_event_ids=ignore_event_ids,
        )
        if not hard_blocks and not conflicts:
            return cursor, candidate_end

        cursor += timedelta(minutes=15)

    return None


def negotiate_calendar_slot(
    requested_start_iso: str | None,
    duration_minutes: int,
    events: list[CalendarEvent],
    config: TwinConfig,
    sender_priority: int,
    reference_now: datetime | None = None,
) -> CalendarProposal:
    """Check availability, enforce buffers/deep-work, and resolve conflicts."""
    now = reference_now or datetime.now()
    duration = duration_minutes or config.default_meeting_minutes

    if not requested_start_iso:
        slot = find_next_available_slot(
            now + timedelta(minutes=30),
            duration,
            events,
            config,
            sender_priority=sender_priority,
        )
        if not slot:
            return CalendarProposal(
                action_type="none",
                explanation="No open slot found within the next 4 days matching your rules.",
            )
        return CalendarProposal(
            action_type="book_alternative",
            proposed_start_iso=slot[0].strftime("%Y-%m-%dT%H:%M:%S"),
            proposed_end_iso=slot[1].strftime("%Y-%m-%dT%H:%M:%S"),
            explanation="No specific time requested; selected earliest rule-compliant slot.",
        )

    req_start = datetime.fromisoformat(requested_start_iso[:19])
    req_end = req_start + timedelta(minutes=duration)

    hard_blocks, conflicts = evaluate_slot(
        req_start, req_end, events, config, sender_priority=sender_priority
    )

    if not hard_blocks and not conflicts:
        return CalendarProposal(
            action_type="book_requested",
            proposed_start_iso=req_start.strftime("%Y-%m-%dT%H:%M:%S"),
            proposed_end_iso=req_end.strftime("%Y-%m-%dT%H:%M:%S"),
            explanation="Requested time satisfies working hours, deep-work blocks, and buffer rules.",
        )

    conflict_labels = list(hard_blocks) + [
        f"Conflicts with '{ev.title}' ({ev.start_iso[11:16]}–{ev.end_iso[11:16]}, priority {ev.priority})"
        for ev in conflicts
    ]

    # Try priority bumping if there are no hard blocks, exactly one flexible lower-priority conflict,
    # and user allows auto-rescheduling lower-priority tasks
    if (
        not hard_blocks
        and config.allow_auto_reschedule_low_priority
        and len(conflicts) == 1
        and conflicts[0].flexible
        and conflicts[0].priority < sender_priority
    ):
        bumped = conflicts[0]
        bumped_duration = int(
            (
                datetime.fromisoformat(bumped.end_iso)
                - datetime.fromisoformat(bumped.start_iso)
            ).total_seconds()
            // 60
        )
        # Reserve the requested window virtually so bumped event doesn't land back on it
        virtual_new_event = CalendarEvent(
            id="virtual-new",
            title="Requested Meeting",
            start_iso=req_start.strftime("%Y-%m-%dT%H:%M:%S"),
            end_iso=req_end.strftime("%Y-%m-%dT%H:%M:%S"),
            priority=sender_priority,
        )
        bumped_slot = find_next_available_slot(
            req_end + timedelta(minutes=config.buffer_minutes),
            max(15, bumped_duration),
            events + [virtual_new_event],
            config,
            sender_priority=bumped.priority,
            ignore_event_ids={bumped.id},
        )
        if bumped_slot:
            return CalendarProposal(
                action_type="reschedule_and_book",
                proposed_start_iso=req_start.strftime("%Y-%m-%dT%H:%M:%S"),
                proposed_end_iso=req_end.strftime("%Y-%m-%dT%H:%M:%S"),
                conflicts=conflict_labels,
                bumped_event_id=bumped.id,
                bumped_event_title=bumped.title,
                bumped_new_start_iso=bumped_slot[0].strftime("%Y-%m-%dT%H:%M:%S"),
                bumped_new_end_iso=bumped_slot[1].strftime("%Y-%m-%dT%H:%M:%S"),
                explanation=(
                    f"Sender priority ({sender_priority}) outranks flexible task "
                    f"'{bumped.title}' (priority {bumped.priority}); moving task to "
                    f"{bumped_slot[0].strftime('%Y-%m-%d %H:%M')}."
                ),
            )

    # Otherwise find next clean alternative slot
    alt = find_next_available_slot(
        max(req_start, now + timedelta(minutes=15)),
        duration,
        events,
        config,
        sender_priority=sender_priority,
    )
    if alt:
        return CalendarProposal(
            action_type="book_alternative",
            proposed_start_iso=alt[0].strftime("%Y-%m-%dT%H:%M:%S"),
            proposed_end_iso=alt[1].strftime("%Y-%m-%dT%H:%M:%S"),
            conflicts=conflict_labels,
            explanation=(
                f"Requested slot blocked ({'; '.join(conflict_labels)}). "
                f"Found next rule-compliant slot at {alt[0].strftime('%Y-%m-%d %H:%M')}."
            ),
        )

    return CalendarProposal(
        action_type="none",
        conflicts=conflict_labels,
        explanation="Requested slot blocked and no alternative slot found within horizon.",
    )
