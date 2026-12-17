"""Guardrail engine enforcing whitelists, sensitivity gates, and approval policies (Step 6)."""

from __future__ import annotations

from src.models import (
    CalendarProposal,
    ContactRule,
    GuardrailOutcome,
    IncomingMessage,
    TriageResult,
    TwinConfig,
)


def find_contact_rule(sender_email: str, config: TwinConfig) -> ContactRule | None:
    target = sender_email.strip().lower()
    for contact in config.priority_contacts:
        if contact.email.strip().lower() == target:
            return contact
    return None


def evaluate_guardrails(
    message: IncomingMessage,
    triage: TriageResult,
    proposal: CalendarProposal,
    config: TwinConfig,
) -> GuardrailOutcome:
    """Decide whether the Twin may auto-execute or must pause for human approval."""
    matched_rules: list[str] = []
    block_reasons: list[str] = []

    contact = find_contact_rule(message.sender_email, config)
    if contact:
        matched_rules.append(
            f"Whitelisted contact: {contact.name} (priority {contact.priority})"
        )
    else:
        matched_rules.append("Sender not on priority whitelist")

    # Gate 1: Sensitive or high-stakes messages never auto-send
    if triage.is_sensitive or triage.category == "high_stakes":
        block_reasons.append("High-stakes or sensitive topic detected (requires human review)")

    # Gate 2: Spam / unknown low-trust messages
    if triage.category == "unknown_or_spam":
        block_reasons.append("Message classified as unknown/spam; auto-reply suppressed")

    # Gate 3: Sender whitelist check
    if not contact:
        if not config.allow_auto_reply_unknown_senders:
            block_reasons.append("Unknown sender blocked by whitelist policy")
        elif proposal.action_type != "none":
            block_reasons.append("Unknown senders cannot auto-book calendar slots")
    else:
        if not contact.auto_reply_allowed:
            block_reasons.append(f"Auto-reply disabled for {contact.name}")
        if proposal.action_type in ("book_requested", "book_alternative", "reschedule_and_book"):
            if not contact.auto_book_allowed:
                block_reasons.append(f"Auto-booking disabled for {contact.name}")

    # Gate 4: Rescheduling existing events requires explicit policy permission
    if proposal.action_type == "reschedule_and_book":
        if not config.allow_auto_reschedule_low_priority:
            block_reasons.append("Auto-rescheduling of lower-priority events is disabled")
        else:
            matched_rules.append("Allowed to reschedule lower-priority flexible event")

    # Gate 5: Low classification confidence
    if triage.confidence < 0.70:
        block_reasons.append(
            f"Classifier confidence ({triage.confidence:.2f}) below auto-execution threshold (0.70)"
        )

    allowed = len(block_reasons) == 0
    return GuardrailOutcome(
        allowed_auto_execute=allowed,
        requires_approval=not allowed,
        matched_rules=matched_rules,
        block_reasons=block_reasons,
    )
