"""AI classification and tone-aware reply drafting with deterministic fallback (Steps 3 & 5)."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta

from src.models import CalendarProposal, IncomingMessage, TriageResult, TwinConfig


TONE_GUIDANCE = {
    "concise": "Short, direct, clear sentences. Zero fluff.",
    "warm_professional": "Polite, appreciative, clear, and professional.",
    "friendly_casual": "Warm, approachable, conversational yet clear.",
    "executive": "Crisp, decisive, action-oriented executive tone.",
}


def _extract_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise ValueError("No JSON object found in LLM output.")
    return json.loads(match.group(0))


def _call_llm_text(prompt: str) -> tuple[str, str]:
    """Try Gemini first, then OpenAI. Returns (response_text, provider_name)."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        try:
            from google import genai

            client = genai.Client(api_key=gemini_key)
            model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
            resp = client.models.generate_content(model=model, contents=prompt)
            if resp and resp.text:
                return resp.text, f"gemini:{model}"
        except Exception:
            pass

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=openai_key)
            model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
            )
            content = resp.choices[0].message.content or ""
            if content:
                return content, f"openai:{model}"
        except Exception:
            pass

    raise RuntimeError("No live AI API available")


def _parse_time_heuristic(text: str, reference_now: datetime) -> tuple[str | None, int]:
    """Extract ISO datetime and duration from common message patterns."""
    # Explicit ISO timestamp e.g. 2026-12-17T14:30:00
    iso_match = re.search(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?)", text)
    dur_match = re.search(r"(\d{1,3})\s*(?:min|minute|minutes)", text, flags=re.I)
    duration = int(dur_match.group(1)) if dur_match else 30

    if iso_match:
        raw = iso_match.group(1)
        if len(raw) == 16:
            raw += ":00"
        return raw, duration

    # Relative day + HH:MM (24h or am/pm)
    day_offset = 1 if "tomorrow" in text.lower() else 0
    target_day = reference_now + timedelta(days=day_offset)

    time_match = re.search(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", text, flags=re.I)
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2))
        ampm = (time_match.group(3) or "").lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        dt = target_day.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return dt.strftime("%Y-%m-%dT%H:%M:%S"), duration

    ampm_only = re.search(r"\b(\d{1,2})\s*(am|pm)\b", text, flags=re.I)
    if ampm_only:
        hour = int(ampm_only.group(1))
        ampm = ampm_only.group(2).lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        dt = target_day.replace(hour=hour, minute=0, second=0, microsecond=0)
        return dt.strftime("%Y-%m-%dT%H:%M:%S"), duration

    return None, duration


def _heuristic_triage(
    message: IncomingMessage, config: TwinConfig, reference_now: datetime
) -> TriageResult:
    combined = f"{message.subject}\n{message.body}".lower()
    matched_sensitive = [kw for kw in config.sensitive_keywords if kw.lower() in combined]

    is_known = any(
        c.email.lower() == message.sender_email.lower() for c in config.priority_contacts
    )
    sender_priority = next(
        (c.priority for c in config.priority_contacts if c.email.lower() == message.sender_email.lower()),
        1,
    )

    if matched_sensitive:
        return TriageResult(
            category="high_stakes",
            urgency="critical" if "urgent" in combined else "high",
            is_sensitive=True,
            summary=f"Sensitive topic detected ({', '.join(matched_sensitive)}). Requires owner review.",
            requested_start_iso=None,
            duration_minutes=config.default_meeting_minutes,
            confidence=0.92,
            reasoning=f"Matched sensitive keywords: {', '.join(matched_sensitive)}.",
            classifier_source="heuristic",
        )

    meeting_cues = ["schedule", "meeting", "call", "walkthrough", "slot", "reschedule", "sync", "meet"]
    if any(cue in combined for cue in meeting_cues):
        req_iso, dur = _parse_time_heuristic(f"{message.subject} {message.body}", reference_now)
        is_reschedule = "reschedule" in combined or "move our" in combined
        urgency = "high" if sender_priority >= 4 or "urgent" in combined else "medium"
        return TriageResult(
            category="reschedule_request" if is_reschedule else "meeting_request",
            urgency=urgency,
            is_sensitive=False,
            summary=f"Meeting request from {message.sender_name}"
            + (f" for {req_iso}" if req_iso else " (no exact time given)."),
            requested_start_iso=req_iso,
            duration_minutes=dur or config.default_meeting_minutes,
            confidence=0.88,
            reasoning="Detected scheduling intent and parsed time/duration.",
            classifier_source="heuristic",
        )

    if not is_known and ("unsubscribe" in combined or "promotion" in combined):
        return TriageResult(
            category="unknown_or_spam",
            urgency="low",
            is_sensitive=False,
            summary="Unsolicited promotional or unknown message.",
            confidence=0.85,
            reasoning="Sender not in whitelist and promotional markers found.",
            classifier_source="heuristic",
        )

    return TriageResult(
        category="routine_query",
        urgency="medium" if sender_priority >= 4 else "low",
        is_sensitive=False,
        summary=f"Routine status/information inquiry from {message.sender_name}.",
        confidence=0.84,
        reasoning="No sensitive keywords or scheduling request detected; classified as routine query.",
        classifier_source="heuristic",
    )


def triage_message(
    message: IncomingMessage, config: TwinConfig, reference_now: datetime | None = None
) -> TriageResult:
    """Classify incoming message using AI API if configured, else deterministic heuristic."""
    now = reference_now or datetime.now()
    contacts_desc = [
        f"{c.name} <{c.email}> (priority {c.priority})" for c in config.priority_contacts
    ]
    prompt = (
        "You are an AI triage classifier for a Personal Digital Twin.\n"
        f"Current local datetime: {now.strftime('%Y-%m-%dT%H:%M:%S')} ({config.timezone}).\n"
        f"Known contacts: {contacts_desc}\n"
        f"Sensitive keywords: {config.sensitive_keywords}\n\n"
        f"Sender: {message.sender_name} <{message.sender_email}>\n"
        f"Subject: {message.subject}\n"
        f"Body:\n{message.body}\n\n"
        "Return ONLY valid JSON with keys:\n"
        "category (one of: routine_query, meeting_request, reschedule_request, high_stakes, unknown_or_spam),\n"
        "urgency (one of: low, medium, high, critical),\n"
        "is_sensitive (boolean),\n"
        "summary (short 1-sentence summary),\n"
        "requested_start_iso (YYYY-MM-DDTHH:MM:SS or null),\n"
        "duration_minutes (integer, default 30),\n"
        "confidence (float 0..1),\n"
        "reasoning (1-2 sentences)."
    )
    try:
        raw, provider = _call_llm_text(prompt)
        data = _extract_json(raw)
        # Always double-check sensitive keywords deterministically as a safety floor
        combined = f"{message.subject}\n{message.body}".lower()
        kw_hit = any(kw.lower() in combined for kw in config.sensitive_keywords)
        is_sensitive = bool(data.get("is_sensitive", False)) or kw_hit
        category = data.get("category", "routine_query")
        if kw_hit:
            category = "high_stakes"
        return TriageResult(
            category=category,
            urgency=data.get("urgency", "medium"),
            is_sensitive=is_sensitive,
            summary=data.get("summary", message.subject),
            requested_start_iso=data.get("requested_start_iso"),
            duration_minutes=int(data.get("duration_minutes") or config.default_meeting_minutes),
            confidence=float(data.get("confidence", 0.85)),
            reasoning=data.get("reasoning", "Classified by AI model."),
            classifier_source=provider,
        )
    except Exception:
        return _heuristic_triage(message, config, now)


def _format_slot(iso_str: str | None) -> str:
    if not iso_str:
        return "TBD"
    dt = datetime.fromisoformat(iso_str[:19])
    return dt.strftime("%a %b %d at %H:%M")


def _heuristic_reply(
    message: IncomingMessage,
    triage: TriageResult,
    proposal: CalendarProposal,
    config: TwinConfig,
) -> str:
    first_name = message.sender_name.split()[0] if message.sender_name else "there"
    owner = config.owner_name

    if triage.is_sensitive or triage.category == "high_stakes":
        return (
            f"Hi {first_name},\n\n"
            f"Thank you for flagging '{message.subject}'. I've marked this as high-priority for {owner}'s direct review and will follow up shortly.\n\n"
            f"Best,\n{owner}'s Assistant"
        )

    if proposal.action_type in ("book_requested", "reschedule_and_book"):
        slot_txt = _format_slot(proposal.proposed_start_iso)
        if config.tone == "concise":
            return f"Hi {first_name}, locked in for {slot_txt}. Calendar invite sent.\n— {owner}"
        if config.tone == "executive":
            return f"{first_name} — Confirmed for {slot_txt}. Invite dispatched.\nBest, {owner}"
        if config.tone == "friendly_casual":
            return f"Hey {first_name}! That works great — I've booked us for {slot_txt}. Talk soon!\n— {owner}"
        return (
            f"Hi {first_name},\n\n"
            f"That works well on my end. I have scheduled our meeting for {slot_txt} and sent over the calendar invite.\n\n"
            f"Best regards,\n{owner}"
        )

    if proposal.action_type == "book_alternative":
        slot_txt = _format_slot(proposal.proposed_start_iso)
        if config.tone == "concise":
            return (
                f"Hi {first_name}, I have a protected focus block/conflict at that time. "
                f"Would {slot_txt} work instead?\n— {owner}"
            )
        return (
            f"Hi {first_name},\n\n"
            f"Thanks for reaching out! I have a scheduling conflict at the requested time, "
            f"but I'm open on {slot_txt}. Let me know if that works and I'll lock it in.\n\n"
            f"Best regards,\n{owner}"
        )

    # Routine query
    if config.tone == "concise":
        return (
            f"Hi {first_name}, thanks for checking in regarding '{message.subject}'. "
            f"All on track — I'll share the latest update shortly.\n— {owner}"
        )
    if config.tone == "friendly_casual":
        return (
            f"Hey {first_name}! Got your note about '{message.subject}'. "
            f"Everything is on track here — I'll ping you with the details soon!\n— {owner}"
        )
    return (
        f"Hi {first_name},\n\n"
        f"Thanks for your message regarding '{message.subject}'. Everything is on track on my end, "
        f"and I will follow up with any additional details shortly.\n\n"
        f"Best regards,\n{owner}"
    )


def draft_reply(
    message: IncomingMessage,
    triage: TriageResult,
    proposal: CalendarProposal,
    config: TwinConfig,
) -> str:
    """Draft a context- and tone-aware reply using AI API if available, else template."""
    tone_desc = TONE_GUIDANCE.get(config.tone, TONE_GUIDANCE["concise"])
    prompt = (
        f"Draft an email reply on behalf of {config.owner_name}.\n"
        f"Tone requirement ({config.tone}): {tone_desc}\n"
        f"Incoming message from {message.sender_name}: {message.body}\n"
        f"Triage summary: {triage.summary} (category={triage.category}, sensitive={triage.is_sensitive})\n"
        f"Calendar proposal: action={proposal.action_type}, "
        f"proposed_slot={proposal.proposed_start_iso}, explanation={proposal.explanation}\n"
        "Write ONLY the ready-to-send email body (no subject line, no markdown fences)."
    )
    try:
        text, _ = _call_llm_text(prompt)
        cleaned = text.strip()
        if cleaned:
            return cleaned
    except Exception:
        pass
    return _heuristic_reply(message, triage, proposal, config)
