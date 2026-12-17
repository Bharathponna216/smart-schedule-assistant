"""Calendar integration layer supporting Demo JSON Calendar and Google Calendar OAuth."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from src.models import CalendarEvent
from src.storage import TwinStorage


GOOGLE_SCOPES = ["https://www.googleapis.com/auth/calendar"]


class CalendarAdapter(Protocol):
    """Interface shared by Demo and Google Calendar backends."""

    def list_events(self, day_start: datetime, day_end: datetime) -> list[CalendarEvent]:
        ...

    def create_event(self, event: CalendarEvent) -> CalendarEvent:
        ...

    def reschedule_event(
        self, event_id: str, new_start_iso: str, new_end_iso: str
    ) -> CalendarEvent | None:
        ...


class DemoCalendarAdapter:
    """Local JSON-backed calendar for instant zero-OAuth testing & hackathon demos."""

    def __init__(self, storage: TwinStorage, default_events_factory=None) -> None:
        self.storage = storage
        self.default_events_factory = default_events_factory

    def _all_events(self) -> list[CalendarEvent]:
        return self.storage.load_demo_events(self.default_events_factory)

    def list_events(self, day_start: datetime, day_end: datetime) -> list[CalendarEvent]:
        results: list[CalendarEvent] = []
        for ev in self._all_events():
            ev_start = datetime.fromisoformat(ev.start_iso)
            ev_end = datetime.fromisoformat(ev.end_iso)
            if ev_end > day_start and ev_start < day_end:
                results.append(ev)
        return sorted(results, key=lambda e: e.start_iso)

    def create_event(self, event: CalendarEvent) -> CalendarEvent:
        events = self._all_events()
        if not event.id:
            event.id = f"evt-{uuid.uuid4().hex[:8]}"
        event.source = "demo"
        events.append(event)
        events.sort(key=lambda e: e.start_iso)
        self.storage.save_demo_events(events)
        return event

    def reschedule_event(
        self, event_id: str, new_start_iso: str, new_end_iso: str
    ) -> CalendarEvent | None:
        events = self._all_events()
        updated: CalendarEvent | None = None
        for ev in events:
            if ev.id == event_id:
                ev.start_iso = new_start_iso
                ev.end_iso = new_end_iso
                updated = ev
                break
        if updated:
            events.sort(key=lambda e: e.start_iso)
            self.storage.save_demo_events(events)
        return updated


class GoogleCalendarAdapter:
    """Live Google Calendar API adapter using OAuth2 desktop flow."""

    def __init__(
        self,
        credentials_path: str | Path = "credentials.json",
        token_path: str | Path = "token.json",
        calendar_id: str = "primary",
        timezone: str = "Asia/Kolkata",
    ) -> None:
        self.credentials_path = Path(credentials_path)
        self.token_path = Path(token_path)
        self.calendar_id = calendar_id
        self.timezone = timezone
        self._service = None

    def is_configured(self) -> bool:
        return self.credentials_path.exists() or self.token_path.exists()

    def authenticate(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build

        creds = None
        if self.token_path.exists():
            creds = Credentials.from_authorized_user_file(str(self.token_path), GOOGLE_SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not self.credentials_path.exists():
                    raise FileNotFoundError(
                        f"Missing {self.credentials_path}. Download your OAuth Desktop client JSON from Google Cloud Console."
                    )
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(self.credentials_path), GOOGLE_SCOPES
                )
                creds = flow.run_local_server(port=0)
            self.token_path.write_text(creds.to_json(), encoding="utf-8")

        self._service = build("calendar", "v3", credentials=creds)
        return self._service

    def _get_service(self):
        if self._service is None:
            return self.authenticate()
        return self._service

    def list_events(self, day_start: datetime, day_end: datetime) -> list[CalendarEvent]:
        service = self._get_service()
        time_min = day_start.strftime("%Y-%m-%dT%H:%M:%SZ")
        time_max = day_end.strftime("%Y-%m-%dT%H:%M:%SZ")
        resp = (
            service.events()
            .list(
                calendarId=self.calendar_id,
                timeMin=time_min,
                timeMax=time_max,
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )
        items = resp.get("items", [])
        events: list[CalendarEvent] = []
        for item in items:
            start_raw = item["start"].get("dateTime") or f"{item['start'].get('date')}T00:00:00"
            end_raw = item["end"].get("dateTime") or f"{item['end'].get('date')}T23:59:00"
            # Strip timezone offset to keep naive local ISO consistent in UI
            start_clean = start_raw[:19]
            end_clean = end_raw[:19]
            desc = item.get("description", "") or ""
            is_flexible = "[flexible]" in desc.lower()
            events.append(
                CalendarEvent(
                    id=item["id"],
                    title=item.get("summary", "(No Title)"),
                    start_iso=start_clean,
                    end_iso=end_clean,
                    priority=2 if is_flexible else 4,
                    flexible=is_flexible,
                    attendees=[a.get("email", "") for a in item.get("attendees", [])],
                    notes=desc,
                    source="google",
                )
            )
        return events

    def create_event(self, event: CalendarEvent) -> CalendarEvent:
        service = self._get_service()
        body = {
            "summary": event.title,
            "description": event.notes,
            "start": {"dateTime": event.start_iso, "timeZone": self.timezone},
            "end": {"dateTime": event.end_iso, "timeZone": self.timezone},
            "attendees": [{"email": email} for email in event.attendees if email],
        }
        created = service.events().insert(calendarId=self.calendar_id, body=body).execute()
        event.id = created["id"]
        event.source = "google"
        return event

    def reschedule_event(
        self, event_id: str, new_start_iso: str, new_end_iso: str
    ) -> CalendarEvent | None:
        service = self._get_service()
        existing = (
            service.events().get(calendarId=self.calendar_id, eventId=event_id).execute()
        )
        existing["start"] = {"dateTime": new_start_iso, "timeZone": self.timezone}
        existing["end"] = {"dateTime": new_end_iso, "timeZone": self.timezone}
        updated = (
            service.events()
            .update(calendarId=self.calendar_id, eventId=event_id, body=existing)
            .execute()
        )
        return CalendarEvent(
            id=updated["id"],
            title=updated.get("summary", "(No Title)"),
            start_iso=new_start_iso,
            end_iso=new_end_iso,
            source="google",
        )


def parse_local_hhmm(day: datetime, hhmm: str) -> datetime:
    hour, minute = [int(p) for p in hhmm.split(":")]
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


def default_window_bounds(anchor: datetime | None = None, days: int = 3) -> tuple[datetime, datetime]:
    base = (anchor or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    return base, base + timedelta(days=days)
