"""Streamlit UI for PS 1.6 — Personal Digital Twin: Autonomous Calendar & Auto-Reply Agent."""

from __future__ import annotations

import os
import uuid
from datetime import datetime

import streamlit as st
from dotenv import load_dotenv

from src.agent import list_pending_plans, process_incoming_message, resolve_pending_plan
from src.calendar_service import (
    DemoCalendarAdapter,
    GoogleCalendarAdapter,
    default_window_bounds,
)
from src.models import CalendarEvent, ContactRule, DeepWorkBlock, IncomingMessage
from src.sample_data import (
    default_demo_config,
    default_demo_events,
    get_sample_messages,
)
from src.storage import TwinStorage

load_dotenv()

st.set_page_config(
    page_title="Personal Digital Twin (PS 1.6)",
    page_icon="🤖",
    layout="wide",
)

storage = TwinStorage(data_dir="data")
config = storage.load_config(default_demo_config)


def get_calendar_adapter(mode: str):
    if mode == "Google Calendar (Live OAuth)":
        creds_path = os.getenv("GOOGLE_CREDENTIALS_PATH", "credentials.json")
        token_path = os.getenv("GOOGLE_TOKEN_PATH", "token.json")
        cal_id = os.getenv("GOOGLE_CALENDAR_ID", "primary")
        return GoogleCalendarAdapter(
            credentials_path=creds_path,
            token_path=token_path,
            calendar_id=cal_id,
            timezone=config.timezone,
        )
    return DemoCalendarAdapter(storage, default_demo_events)


# --- Sidebar: Mode, AI Status & Demo Controls ---
with st.sidebar:
    st.title("🤖 Digital Twin")
    st.caption("PS 1.6 · Autonomous Calendar & Auto-Reply Agent")

    calendar_mode = st.radio(
        "Calendar Backend",
        ["Demo Calendar (Offline-Ready)", "Google Calendar (Live OAuth)"],
        index=0,
    )
    calendar = get_calendar_adapter(calendar_mode)

    if calendar_mode == "Google Calendar (Live OAuth)":
        if isinstance(calendar, GoogleCalendarAdapter) and not calendar.is_configured():
            st.warning(
                "Add `credentials.json` (Google OAuth Desktop client) in the project root to connect Google Calendar."
            )
        elif st.button("Authorize / Test Google Calendar", use_container_width=True):
            try:
                calendar.authenticate()
                st.success("Google Calendar connected!")
            except Exception as exc:
                st.error(f"Google OAuth failed: {exc}")

    gemini_ready = bool(os.getenv("GEMINI_API_KEY", "").strip())
    openai_ready = bool(os.getenv("OPENAI_API_KEY", "").strip())
    if gemini_ready:
        st.success("AI Engine: Gemini API active")
    elif openai_ready:
        st.success("AI Engine: OpenAI API active")
    else:
        st.info("AI Engine: Built-in Heuristic Mode (add GEMINI_API_KEY or OPENAI_API_KEY in .env for LLM mode)")

    st.divider()
    pending_count = len(list_pending_plans(storage))
    audit_count = len(storage.list_audit())
    col_m1, col_m2 = st.columns(2)
    col_m1.metric("Pending", pending_count)
    col_m2.metric("Audit Logs", audit_count)

    st.divider()
    if st.button("🔄 Reset Demo Data", use_container_width=True):
        storage.reset_all(default_demo_config(), default_demo_events())
        st.session_state.pop("last_plan", None)
        st.success("Reset to clean demo state.")
        st.rerun()


st.header("Personal Digital Twin — Operations Console")

tab_inbox, tab_approvals, tab_calendar, tab_rules, tab_audit = st.tabs(
    [
        "1. Inbox & Live Triage",
        f"2. Approval Queue ({pending_count})",
        "3. Calendar & Conflicts",
        "4. Rules & Contacts",
        "5. Action Audit Log",
    ]
)


# ==============================================================================
# TAB 1: INBOX & LIVE TRIAGE (Steps 2-7)
# ==============================================================================
with tab_inbox:
    st.subheader("Receive & Process Incoming Message")
    samples = get_sample_messages()
    selected_sample = st.selectbox(
        "Load a realistic scenario (or edit fields below to test custom messages):",
        ["Custom Message"] + list(samples.keys()),
    )

    if selected_sample != "Custom Message":
        sample_msg = samples[selected_sample]
        default_name = sample_msg.sender_name
        default_email = sample_msg.sender_email
        default_subject = sample_msg.subject
        default_body = sample_msg.body
    else:
        default_name = "Samira Patel"
        default_email = "priya.team@woxsen-demo.in"
        default_subject = "Sync on prototype demo"
        default_body = f"Hi {config.owner_name}, can we meet today at 15:00 for 30 minutes to test the final demo?"

    with st.form("incoming_message_form"):
        c1, c2 = st.columns(2)
        sender_name = c1.text_input("Sender Name", value=default_name)
        sender_email = c2.text_input("Sender Email", value=default_email)
        subject = st.text_input("Subject", value=default_subject)
        body = st.text_area("Message Body", value=default_body, height=120)
        submitted = st.form_submit_button("⚡ Run Digital Twin Workflow", type="primary")

    if submitted:
        msg = IncomingMessage(
            id=f"msg-{uuid.uuid4().hex[:8]}",
            sender_name=sender_name.strip(),
            sender_email=sender_email.strip(),
            subject=subject.strip(),
            body=body.strip(),
            received_at=datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        )
        try:
            plan = process_incoming_message(msg, config, calendar, storage)
            st.session_state["last_plan"] = plan
            st.rerun()
        except Exception as exc:
            st.error(f"Workflow execution failed: {exc}")

    last_plan = st.session_state.get("last_plan")
    if last_plan:
        st.divider()
        st.subheader("Agent Decision Trace (Steps 3 → 8)")
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Category", last_plan.triage.category)
        s2.metric("Urgency", last_plan.triage.urgency.upper())
        s3.metric("Calendar Action", last_plan.calendar_proposal.action_type)
        s4.metric("Status", last_plan.status.upper())

        c_left, c_right = st.columns(2)
        with c_left:
            st.markdown("**Step 3 — Triage & Intent**")
            st.write(f"- **Summary:** {last_plan.triage.summary}")
            st.write(f"- **Sensitive Flag:** `{last_plan.triage.is_sensitive}`")
            st.write(f"- **Classifier:** `{last_plan.triage.classifier_source}` (confidence `{last_plan.triage.confidence:.2f}`)")
            st.write(f"- **Reasoning:** {last_plan.triage.reasoning}")

            st.markdown("**Steps 4 & 5 — Calendar Negotiation**")
            st.write(f"- **Decision:** `{last_plan.calendar_proposal.action_type}`")
            if last_plan.calendar_proposal.proposed_start_iso:
                st.write(
                    f"- **Proposed Slot:** `{last_plan.calendar_proposal.proposed_start_iso}` → `{last_plan.calendar_proposal.proposed_end_iso}`"
                )
            if last_plan.calendar_proposal.bumped_event_title:
                st.warning(
                    f"Rescheduled lower-priority task **'{last_plan.calendar_proposal.bumped_event_title}'** "
                    f"to `{last_plan.calendar_proposal.bumped_new_start_iso}`"
                )
            st.write(f"- **Details:** {last_plan.calendar_proposal.explanation}")

        with c_right:
            st.markdown("**Step 6 — Guardrails Check**")
            for rule in last_plan.guardrail.matched_rules:
                st.write(f"✅ {rule}")
            for block in last_plan.guardrail.block_reasons:
                st.error(f"🛑 {block}")

            st.markdown(f"**Step 7 — Drafted Reply (Tone: `{config.tone}`)**")
            st.code(last_plan.draft_reply, language=None)
            if last_plan.status == "auto_executed":
                st.success("Auto-executed and recorded in Audit Log.")
            else:
                st.warning("Paused by Guardrails — open the **Approval Queue** tab to Approve or Reject.")


# ==============================================================================
# TAB 2: APPROVAL QUEUE (Step 7)
# ==============================================================================
with tab_approvals:
    st.subheader("Guardrail Approval Queue")
    pending = list_pending_plans(storage)
    if not pending:
        st.info("No pending actions! Actions blocked by guardrails appear here for 1-click review.")
    else:
        for plan in pending:
            with st.container(border=True):
                st.markdown(
                    f"**From:** {plan.message.sender_name} (`{plan.message.sender_email}`) · "
                    f"**Subject:** {plan.message.subject}"
                )
                st.caption(
                    f"Category: `{plan.triage.category}` | Urgency: `{plan.triage.urgency}` | "
                    f"Blocked because: {', '.join(plan.guardrail.block_reasons)}"
                )
                if plan.calendar_proposal.proposed_start_iso:
                    st.write(
                        f"📅 Proposed calendar action: `{plan.calendar_proposal.action_type}` at "
                        f"`{plan.calendar_proposal.proposed_start_iso}` — {plan.calendar_proposal.explanation}"
                    )
                edited_reply = st.text_area(
                    "Review / Edit Reply",
                    value=plan.draft_reply,
                    key=f"reply_edit_{plan.plan_id}",
                    height=110,
                )
                b1, b2, _ = st.columns([1, 1, 4])
                if b1.button("✅ Approve & Execute", key=f"approve_{plan.plan_id}", type="primary"):
                    resolve_pending_plan(
                        plan.plan_id,
                        approve=True,
                        edited_reply=edited_reply,
                        config=config,
                        calendar=calendar,
                        storage=storage,
                    )
                    st.success("Approved and executed!")
                    st.rerun()
                if b2.button("❌ Reject", key=f"reject_{plan.plan_id}"):
                    resolve_pending_plan(
                        plan.plan_id,
                        approve=False,
                        edited_reply=edited_reply,
                        config=config,
                        calendar=calendar,
                        storage=storage,
                    )
                    st.info("Action rejected and logged.")
                    st.rerun()


# ==============================================================================
# TAB 3: CALENDAR & CONFLICTS (Step 4)
# ==============================================================================
with tab_calendar:
    st.subheader("Schedule & Protected Deep-Work Blocks")
    try:
        win_start, win_end = default_window_bounds(days=4)
        events = calendar.list_events(win_start, win_end)
        if not events:
            st.info("No events found in the next 4 days.")
        else:
            rows = [
                {
                    "Start": ev.start_iso.replace("T", " "),
                    "End": ev.end_iso[11:16],
                    "Title": ev.title,
                    "Priority": ev.priority,
                    "Flexible": "Yes" if ev.flexible else "No",
                    "Source": ev.source,
                }
                for ev in events
            ]
            st.dataframe(rows, use_container_width=True, hide_index=True)
    except Exception as exc:
        st.error(f"Could not load calendar events: {exc}")

    with st.expander("➕ Add Test Event to Calendar"):
        with st.form("add_event_form"):
            e_title = st.text_input("Event Title", value="Team Brainstorm")
            ec1, ec2, ec3 = st.columns(3)
            today_str = datetime.now().strftime("%Y-%m-%d")
            e_date = ec1.text_input("Date (YYYY-MM-DD)", value=today_str)
            e_start = ec2.text_input("Start (HH:MM)", value="12:00")
            e_end = ec3.text_input("End (HH:MM)", value="12:30")
            ec4, ec5 = st.columns(2)
            e_prio = ec4.slider("Priority (1=Low, 5=Critical)", 1, 5, 2)
            e_flex = ec5.checkbox("Flexible (can be bumped by higher priority)", value=True)
            if st.form_submit_button("Add Event"):
                calendar.create_event(
                    CalendarEvent(
                        id=f"evt-{uuid.uuid4().hex[:6]}",
                        title=e_title,
                        start_iso=f"{e_date}T{e_start}:00",
                        end_iso=f"{e_date}T{e_end}:00",
                        priority=e_prio,
                        flexible=e_flex,
                    )
                )
                st.success("Event added!")
                st.rerun()


# ==============================================================================
# TAB 4: RULES & CONTACTS (Step 1)
# ==============================================================================
with tab_rules:
    st.subheader("Configure Digital Twin Rules, Contacts & Tone")
    with st.form("rules_form"):
        rc1, rc2, rc3 = st.columns(3)
        owner_name = rc1.text_input("Your Name", value=config.owner_name)
        work_start = rc2.text_input("Meeting Hours Start (HH:MM)", value=config.work_start)
        work_end = rc3.text_input("Meeting Hours End (HH:MM)", value=config.work_end)

        rc4, rc5, rc6 = st.columns(3)
        buffer_minutes = rc4.number_input(
            "Buffer Between Meetings (min)", min_value=0, max_value=60, value=config.buffer_minutes
        )
        tone = rc5.selectbox(
            "Auto-Reply Tone",
            ["concise", "warm_professional", "friendly_casual", "executive"],
            index=["concise", "warm_professional", "friendly_casual", "executive"].index(config.tone),
        )
        default_dur = rc6.number_input(
            "Default Meeting Length (min)", min_value=15, max_value=120, value=config.default_meeting_minutes
        )

        g1, g2 = st.columns(2)
        allow_unknown = g1.checkbox(
            "Allow auto-reply to unknown senders (not recommended)",
            value=config.allow_auto_reply_unknown_senders,
        )
        allow_reschedule = g2.checkbox(
            "Allow auto-rescheduling lower-priority flexible tasks",
            value=config.allow_auto_reschedule_low_priority,
        )

        st.markdown("**Protected Deep-Work Blocks**")
        dw_lines = "\n".join(
            f"{b.label}|{b.start_time}|{b.end_time}|{'vip_ok' if b.allow_vip_override else 'strict'}"
            for b in config.deep_work_blocks
        )
        dw_input = st.text_area(
            "One per line: Label|HH:MM|HH:MM|vip_ok_or_strict",
            value=dw_lines,
            height=90,
        )

        st.markdown("**Priority Whitelist Contacts**")
        contact_lines = "\n".join(
            f"{c.name}|{c.email}|{c.priority}|{'reply' if c.auto_reply_allowed else 'no_reply'}|{'book' if c.auto_book_allowed else 'no_book'}"
            for c in config.priority_contacts
        )
        contacts_input = st.text_area(
            "One per line: Name|email|priority(1-5)|reply/no_reply|book/no_book",
            value=contact_lines,
            height=110,
        )

        if st.form_submit_button("💾 Save Twin Rules", type="primary"):
            new_blocks = []
            for line in dw_input.splitlines():
                parts = [p.strip() for p in line.split("|")]
                if len(parts) >= 3:
                    new_blocks.append(
                        DeepWorkBlock(
                            label=parts[0],
                            start_time=parts[1],
                            end_time=parts[2],
                            allow_vip_override=(len(parts) > 3 and parts[3] == "vip_ok"),
                        )
                    )
            new_contacts = []
            for line in contacts_input.splitlines():
                parts = [p.strip() for p in line.split("|")]
                if len(parts) >= 3:
                    new_contacts.append(
                        ContactRule(
                            name=parts[0],
                            email=parts[1],
                            priority=int(parts[2]),
                            auto_reply_allowed=(len(parts) <= 3 or parts[3] == "reply"),
                            auto_book_allowed=(len(parts) > 4 and parts[4] == "book"),
                        )
                    )
            config.owner_name = owner_name.strip()
            config.work_start = work_start.strip()
            config.work_end = work_end.strip()
            config.buffer_minutes = int(buffer_minutes)
            config.tone = tone
            config.default_meeting_minutes = int(default_dur)
            config.allow_auto_reply_unknown_senders = allow_unknown
            config.allow_auto_reschedule_low_priority = allow_reschedule
            config.deep_work_blocks = new_blocks
            config.priority_contacts = new_contacts
            storage.save_config(config)
            st.success("Twin configuration saved!")
            st.rerun()


# ==============================================================================
# TAB 5: ACTION AUDIT LOG (Step 8)
# ==============================================================================
with tab_audit:
    st.subheader("Action Audit Log")
    entries = storage.list_audit(limit=100)
    if not entries:
        st.info("No actions recorded yet. Run a message in Tab 1 to populate the audit log.")
    else:
        summary_rows = [
            {
                "Timestamp": e.timestamp.replace("T", " "),
                "Sender": e.sender_email,
                "Subject": e.subject,
                "Category": e.category,
                "Urgency": e.urgency,
                "Status": e.status,
                "Action": e.action_taken,
                "Calendar Diff": e.calendar_diff,
            }
            for e in entries
        ]
        st.dataframe(summary_rows, use_container_width=True, hide_index=True)

        st.markdown("**Inspect Audit Entry Details**")
        for e in entries[:10]:
            with st.expander(f"[{e.timestamp[11:19]}] {e.status.upper()} — {e.subject} ({e.sender_email})"):
                st.write(f"**Action Taken:** {e.action_taken}")
                st.write(f"**Reason / Rule:** {e.reason}")
                st.write(f"**Calendar Diff:** {e.calendar_diff}")
                st.code(e.reply_text, language=None)
