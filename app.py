"""Streamlit UI for PS 1.6 — Personal Digital Twin: Autonomous Calendar & Auto-Reply Agent."""

from __future__ import annotations

import html
import os
import uuid
from datetime import datetime

import pandas as pd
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
    page_title="Personal Digital Twin · PS 1.6",
    page_icon="🤖",
    layout="wide",
)

# --- Custom Executive Dark Theme CSS ---
st.markdown(
    """
    <style>
    .block-container {
        padding-top: 1.5rem;
        padding-bottom: 2rem;
    }
    .hero-banner {
        background: linear-gradient(135deg, rgba(99,102,241,0.18) 0%, rgba(16,185,129,0.10) 100%);
        border: 1px solid rgba(99,102,241,0.35);
        border-radius: 14px;
        padding: 1.1rem 1.4rem;
        margin-bottom: 1rem;
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 0.75rem;
    }
    .hero-title {
        font-size: 1.55rem;
        font-weight: 700;
        color: #F9FAFB;
        margin: 0;
        line-height: 1.2;
    }
    .hero-sub {
        font-size: 0.9rem;
        color: #9CA3AF;
        margin-top: 0.25rem;
    }
    .team-badge {
        background: rgba(99,102,241,0.22);
        border: 1px solid rgba(129,140,248,0.5);
        color: #C7D2FE;
        padding: 0.35rem 0.85rem;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 600;
        letter-spacing: 0.02em;
    }
    .kpi-card {
        background: #111827;
        border: 1px solid #1F2937;
        border-radius: 12px;
        padding: 0.85rem 1rem;
    }
    .kpi-label {
        font-size: 0.78rem;
        color: #9CA3AF;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
    .kpi-value {
        font-size: 1.65rem;
        font-weight: 700;
        color: #F9FAFB;
        margin-top: 0.15rem;
    }
    .pill {
        display: inline-block;
        padding: 0.2rem 0.65rem;
        border-radius: 999px;
        font-size: 0.75rem;
        font-weight: 600;
        letter-spacing: 0.03em;
    }
    .pill-green { background: rgba(16,185,129,0.18); color: #6EE7B7; border: 1px solid rgba(16,185,129,0.4); }
    .pill-amber { background: rgba(245,158,11,0.18); color: #FCD34D; border: 1px solid rgba(245,158,11,0.4); }
    .pill-red { background: rgba(239,68,68,0.18); color: #FCA5A5; border: 1px solid rgba(239,68,68,0.4); }
    .pill-indigo { background: rgba(99,102,241,0.20); color: #C7D2FE; border: 1px solid rgba(99,102,241,0.45); }
    .email-card {
        background: #0F172A;
        border: 1px solid #1E293B;
        border-left: 4px solid #6366F1;
        border-radius: 10px;
        padding: 0.9rem 1.1rem;
        margin-top: 0.4rem;
    }
    .email-meta {
        font-size: 0.8rem;
        color: #94A3B8;
        margin-bottom: 0.55rem;
        border-bottom: 1px solid #1E293B;
        padding-bottom: 0.45rem;
    }
    .email-body {
        font-size: 0.92rem;
        color: #E2E8F0;
        white-space: pre-wrap;
        line-height: 1.5;
    }
    .timeline-slot {
        border-radius: 10px;
        padding: 0.7rem 1rem;
        margin-bottom: 0.55rem;
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 0.5rem;
    }
    .slot-deepwork {
        background: rgba(139,92,246,0.14);
        border: 1px dashed rgba(167,139,250,0.55);
    }
    .slot-fixed {
        background: rgba(16,185,129,0.12);
        border: 1px solid rgba(16,185,129,0.4);
    }
    .slot-flex {
        background: rgba(59,130,246,0.12);
        border: 1px solid rgba(59,130,246,0.4);
    }
    .slot-auto {
        background: rgba(99,102,241,0.18);
        border: 1px solid rgba(129,140,248,0.6);
    }
    </style>
    """,
    unsafe_allow_html=True,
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


def _calc_focus_hours() -> float:
    total_mins = 0
    for b in config.deep_work_blocks:
        try:
            sh, sm = [int(x) for x in b.start_time.split(":")]
            eh, em = [int(x) for x in b.end_time.split(":")]
            total_mins += max(0, (eh * 60 + em) - (sh * 60 + sm))
        except Exception:
            continue
    return round(total_mins / 60.0, 1)


def _status_pill(status: str) -> str:
    if status == "auto_executed":
        return '<span class="pill pill-green">AUTO-EXECUTED</span>'
    if status == "pending_approval":
        return '<span class="pill pill-amber">HELD FOR APPROVAL</span>'
    if status == "approved":
        return '<span class="pill pill-green">APPROVED</span>'
    return '<span class="pill pill-red">REJECTED</span>'


# --- Sidebar: Mode, AI Status & Demo Controls ---
with st.sidebar:
    st.title("🤖 Digital Twin")
    st.caption("Autonomous Calendar & Auto-Reply Agent")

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
        st.info(
            "AI Engine: Built-in Heuristic Mode (add GEMINI_API_KEY or OPENAI_API_KEY in .env for LLM mode)"
        )

    st.divider()
    st.markdown("**Quick Demo Controls**")
    if st.button("🔄 Reset Demo Data", use_container_width=True):
        storage.reset_all(default_demo_config(), default_demo_events())
        st.session_state.pop("last_plan", None)
        st.session_state.pop("batch_plans", None)
        st.success("Reset to clean demo state.")
        st.rerun()


# --- Hero Header & Top KPI Strip ---
pending_plans = list_pending_plans(storage)
audit_entries = storage.list_audit(limit=100)
auto_handled = sum(1 for e in audit_entries if e.status == "auto_executed")
conflicts_resolved = sum(
    1
    for e in audit_entries
    if "Moved" in e.calendar_diff or "Proposed alternative" in e.calendar_diff
)
focus_hours = _calc_focus_hours()

st.markdown(
    f"""
    <div class="hero-banner">
        <div>
            <div class="hero-title">Personal Digital Twin — Operations Console</div>
            <div class="hero-sub">
                Owner: <strong>{html.escape(config.owner_name)}</strong> ·
                Hours: <strong>{html.escape(config.work_start)}–{html.escape(config.work_end)}</strong> ·
                Tone: <strong>{html.escape(config.tone)}</strong> ·
                Buffer: <strong>{config.buffer_minutes} min</strong>
            </div>
        </div>
        <div class="team-badge">Team Gunners · PS 1.6</div>
    </div>
    """,
    unsafe_allow_html=True,
)

k1, k2, k3, k4 = st.columns(4)
k1.markdown(
    f'<div class="kpi-card"><div class="kpi-label">Auto-Handled</div><div class="kpi-value">{auto_handled}</div></div>',
    unsafe_allow_html=True,
)
k2.markdown(
    f'<div class="kpi-card"><div class="kpi-label">Awaiting Approval</div><div class="kpi-value">{len(pending_plans)}</div></div>',
    unsafe_allow_html=True,
)
k3.markdown(
    f'<div class="kpi-card"><div class="kpi-label">Conflicts Resolved</div><div class="kpi-value">{conflicts_resolved}</div></div>',
    unsafe_allow_html=True,
)
k4.markdown(
    f'<div class="kpi-card"><div class="kpi-label">Protected Focus / Day</div><div class="kpi-value">{focus_hours}h</div></div>',
    unsafe_allow_html=True,
)

st.write("")

tab_inbox, tab_approvals, tab_calendar, tab_rules, tab_audit = st.tabs(
    [
        "1. Inbox & Live Triage",
        f"2. Approval Queue ({len(pending_plans)})",
        "3. Calendar & Conflicts",
        "4. Rules & Contacts",
        f"5. Action Audit Log ({len(audit_entries)})",
    ]
)


# ==============================================================================
# TAB 1: INBOX & LIVE TRIAGE (Steps 2-7)
# ==============================================================================
with tab_inbox:
    top_left, top_right = st.columns([3, 1.4])
    with top_left:
        st.subheader("Receive & Process Incoming Message")
    with top_right:
        if st.button(
            "▶ Simulate Full Day (Run All 4 Scenarios)",
            use_container_width=True,
            help="Resets to clean demo state and runs all 4 realistic scenarios sequentially.",
        ):
            storage.reset_all(config, default_demo_events())
            batch = []
            for sample in get_sample_messages().values():
                batch.append(process_incoming_message(sample, config, calendar, storage))
            st.session_state["batch_plans"] = batch
            st.session_state["last_plan"] = batch[-1]
            st.rerun()

    batch_plans = st.session_state.get("batch_plans")
    if batch_plans:
        st.markdown("**Full-Day Simulation Results**")
        bcols = st.columns(len(batch_plans))
        for idx, bplan in enumerate(batch_plans):
            with bcols[idx]:
                with st.container(border=True):
                    st.markdown(_status_pill(bplan.status), unsafe_allow_html=True)
                    st.markdown(f"**{bplan.message.sender_name}**")
                    st.caption(bplan.message.subject)
                    st.write(f"Category: `{bplan.triage.category}`")
                    st.write(f"Calendar: `{bplan.calendar_proposal.action_type}`")

    samples = get_sample_messages()
    selected_sample = st.selectbox(
        "Load a realistic scenario (or choose Custom Message to test your own):",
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
        default_body = (
            f"Hi {config.owner_name}, can we meet today at 15:00 for 30 minutes to test the final demo?"
        )

    with st.form("incoming_message_form"):
        c1, c2 = st.columns(2)
        sender_name = c1.text_input("Sender Name", value=default_name)
        sender_email = c2.text_input("Sender Email", value=default_email)
        subject = st.text_input("Subject", value=default_subject)
        body = st.text_area("Message Body", value=default_body, height=110)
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
            st.session_state.pop("batch_plans", None)
            st.rerun()
        except Exception as exc:
            st.error(f"Workflow execution failed: {exc}")

    last_plan = st.session_state.get("last_plan")
    if last_plan:
        st.divider()
        st.markdown(
            f"### Latest Decision Trace &nbsp; {_status_pill(last_plan.status)}",
            unsafe_allow_html=True,
        )
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Category", last_plan.triage.category)
        s2.metric("Urgency", last_plan.triage.urgency.upper())
        s3.metric("Calendar Action", last_plan.calendar_proposal.action_type)
        s4.metric("Confidence", f"{last_plan.triage.confidence:.0%}")

        c_left, c_right = st.columns(2)
        with c_left:
            with st.container(border=True):
                st.markdown("**Step 3 — Triage & Intent**")
                st.write(f"- **Summary:** {last_plan.triage.summary}")
                st.write(f"- **Sensitive Topic:** `{last_plan.triage.is_sensitive}`")
                st.write(f"- **Classifier:** `{last_plan.triage.classifier_source}`")
                st.write(f"- **Reasoning:** {last_plan.triage.reasoning}")

            with st.container(border=True):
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
                st.write(f"- **Explanation:** {last_plan.calendar_proposal.explanation}")

        with c_right:
            with st.container(border=True):
                st.markdown("**Step 6 — Guardrails Evaluation**")
                for rule in last_plan.guardrail.matched_rules:
                    st.write(f"✅ {rule}")
                for block in last_plan.guardrail.block_reasons:
                    st.error(f"🛑 {block}")

            st.markdown(f"**Step 7 — Drafted Reply (Tone: `{config.tone}`)**")
            st.markdown(
                f"""
                <div class="email-card">
                    <div class="email-meta">
                        <strong>To:</strong> {html.escape(last_plan.message.sender_name)} &lt;{html.escape(last_plan.message.sender_email)}&gt;<br/>
                        <strong>Subject:</strong> Re: {html.escape(last_plan.message.subject)}
                    </div>
                    <div class="email-body">{html.escape(last_plan.draft_reply)}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.write("")
            if last_plan.status == "auto_executed":
                st.success("Auto-executed and recorded in Audit Log (Tab 5).")
            else:
                st.warning(
                    "Paused by Guardrails — open **Tab 2 (Approval Queue)** to edit, approve, or reject."
                )


# ==============================================================================
# TAB 2: APPROVAL QUEUE (Step 7)
# ==============================================================================
with tab_approvals:
    st.subheader("Guardrail Approval Queue")
    if not pending_plans:
        st.info(
            "No pending actions! Actions blocked by guardrails appear here for 1-click review."
        )
    else:
        for plan in pending_plans:
            with st.container(border=True):
                st.markdown(
                    f"{_status_pill(plan.status)} &nbsp; **From:** {html.escape(plan.message.sender_name)} "
                    f"(`{html.escape(plan.message.sender_email)}`) · **Subject:** {html.escape(plan.message.subject)}",
                    unsafe_allow_html=True,
                )
                st.caption(
                    f"Category: `{plan.triage.category}` | Urgency: `{plan.triage.urgency}` | "
                    f"Guardrail Hold: {', '.join(plan.guardrail.block_reasons)}"
                )
                if plan.calendar_proposal.proposed_start_iso:
                    st.write(
                        f"📅 Proposed calendar action: `{plan.calendar_proposal.action_type}` at "
                        f"`{plan.calendar_proposal.proposed_start_iso}` — {plan.calendar_proposal.explanation}"
                    )
                edited_reply = st.text_area(
                    "Review / Edit Reply Before Sending",
                    value=plan.draft_reply,
                    key=f"reply_edit_{plan.plan_id}",
                    height=110,
                )
                b1, b2, _ = st.columns([1.2, 1, 4])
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
    st.subheader("Visual Schedule & Protected Deep-Work Timeline")
    st.markdown(
        '<span class="pill pill-indigo">Protected Deep Work</span> '
        '<span class="pill pill-green">Fixed / High-Priority</span> '
        '<span class="pill pill-amber" style="background:rgba(59,130,246,0.18);color:#93C5FD;border-color:rgba(59,130,246,0.4)">Flexible Task</span>',
        unsafe_allow_html=True,
    )
    st.write("")

    try:
        win_start, win_end = default_window_bounds(days=4)
        events = calendar.list_events(win_start, win_end)

        # Build merged visual timeline per day (events + configured deep-work blocks)
        days_present = sorted(
            {ev.start_iso[:10] for ev in events} | {datetime.now().strftime("%Y-%m-%d")}
        )
        for day_str in days_present:
            st.markdown(f"#### 📅 {day_str}")
            timeline_items = []
            for block in config.deep_work_blocks:
                timeline_items.append(
                    {
                        "sort_key": f"{day_str}T{block.start_time}:00",
                        "time_range": f"{block.start_time} – {block.end_time}",
                        "title": f"🛡️ {block.label}",
                        "meta": "VIP override allowed" if block.allow_vip_override else "Strict block",
                        "css": "slot-deepwork",
                        "badge": '<span class="pill pill-indigo">DEEP WORK</span>',
                    }
                )
            for ev in events:
                if ev.start_iso[:10] != day_str:
                    continue
                is_auto = "Auto-scheduled" in ev.notes
                css = "slot-auto" if is_auto else ("slot-flex" if ev.flexible else "slot-fixed")
                badge_txt = "AUTO-BOOKED" if is_auto else ("FLEXIBLE" if ev.flexible else "FIXED")
                badge_cls = "pill-indigo" if is_auto else ("pill-amber" if ev.flexible else "pill-green")
                timeline_items.append(
                    {
                        "sort_key": ev.start_iso,
                        "time_range": f"{ev.start_iso[11:16]} – {ev.end_iso[11:16]}",
                        "title": ev.title,
                        "meta": f"Priority {ev.priority} · {ev.source}",
                        "css": css,
                        "badge": f'<span class="pill {badge_cls}">{badge_txt}</span>',
                    }
                )
            timeline_items.sort(key=lambda x: x["sort_key"])
            for item in timeline_items:
                st.markdown(
                    f"""
                    <div class="timeline-slot {item['css']}">
                        <div>
                            <strong>{html.escape(item['time_range'])}</strong> &nbsp;·&nbsp;
                            <strong>{html.escape(item['title'])}</strong>
                            <div style="font-size:0.78rem;color:#9CA3AF;">{html.escape(item['meta'])}</div>
                        </div>
                        <div>{item['badge']}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        with st.expander("📋 Raw Calendar Table"):
            if events:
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
    dw_df = pd.DataFrame(
        [
            {
                "Label": b.label,
                "Start (HH:MM)": b.start_time,
                "End (HH:MM)": b.end_time,
                "VIP Override": b.allow_vip_override,
            }
            for b in config.deep_work_blocks
        ]
    )
    edited_dw = st.data_editor(
        dw_df,
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        key="dw_editor",
    )

    st.markdown("**Priority Whitelist Contacts**")
    contacts_df = pd.DataFrame(
        [
            {
                "Name": c.name,
                "Email": c.email,
                "Priority (1-5)": c.priority,
                "Auto-Reply": c.auto_reply_allowed,
                "Auto-Book": c.auto_book_allowed,
            }
            for c in config.priority_contacts
        ]
    )
    edited_contacts = st.data_editor(
        contacts_df,
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        column_config={
            "Priority (1-5)": st.column_config.NumberColumn(min_value=1, max_value=5, step=1)
        },
        key="contacts_editor",
    )

    if st.button("💾 Save Twin Rules", type="primary"):
        new_blocks = []
        for _, row in edited_dw.iterrows():
            if pd.notna(row.get("Label")) and str(row.get("Label")).strip():
                new_blocks.append(
                    DeepWorkBlock(
                        label=str(row["Label"]).strip(),
                        start_time=str(row.get("Start (HH:MM)", "09:30")).strip(),
                        end_time=str(row.get("End (HH:MM)", "11:30")).strip(),
                        allow_vip_override=bool(row.get("VIP Override", False)),
                    )
                )
        new_contacts = []
        for _, row in edited_contacts.iterrows():
            if pd.notna(row.get("Email")) and str(row.get("Email")).strip():
                new_contacts.append(
                    ContactRule(
                        name=str(row.get("Name", "Contact")).strip(),
                        email=str(row["Email"]).strip(),
                        priority=int(row.get("Priority (1-5)", 3) or 3),
                        auto_reply_allowed=bool(row.get("Auto-Reply", True)),
                        auto_book_allowed=bool(row.get("Auto-Book", False)),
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
    if not audit_entries:
        st.info("No actions recorded yet. Run a message or 'Simulate Full Day' in Tab 1.")
    else:
        status_filter = st.multiselect(
            "Filter by status",
            ["auto_executed", "pending_approval", "approved", "rejected"],
            default=["auto_executed", "pending_approval", "approved", "rejected"],
        )
        filtered = [e for e in audit_entries if e.status in status_filter]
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
            for e in filtered
        ]
        st.dataframe(summary_rows, use_container_width=True, hide_index=True)

        st.markdown("**Detailed Trace Inspector**")
        for e in filtered[:10]:
            with st.expander(
                f"[{e.timestamp[11:19]}] {e.status.upper()} — {e.subject} ({e.sender_email})"
            ):
                st.markdown(_status_pill(e.status), unsafe_allow_html=True)
                st.write(f"**Action Taken:** {e.action_taken}")
                st.write(f"**Rule / Reasoning:** {e.reason}")
                st.write(f"**Calendar Diff:** {e.calendar_diff}")
                st.markdown(
                    f"""
                    <div class="email-card">
                        <div class="email-meta"><strong>Reply Snapshot</strong></div>
                        <div class="email-body">{html.escape(e.reply_text)}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
