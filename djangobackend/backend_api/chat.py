"""The AI assistant behind POST /api/chat/.

Gemini answers the user's message with their recent chat history as context.
It can't see the database directly; instead it calls the read-only tools
below (list_calendars, list_events, get_event), which only ever query the
signed-in user's own data. The tool results go back to Gemini, which then
writes the reply.
"""

import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from .models import Calendar, Event

logger = logging.getLogger(__name__)

# How many past messages (user + model) to send as context.
HISTORY_LIMIT = 40
# Rounds of tool calls allowed per message before giving up.
MAX_TOOL_ROUNDS = 6
# Cap on events returned by one list_events call, to bound prompt size.
MAX_EVENTS = 100
# list_events window when the model doesn't give one.
DEFAULT_WINDOW = timedelta(days=30)


class ChatError(Exception):
    """A failure to report to the client as `{"detail": message}`."""

    def __init__(self, message, status=502):
        super().__init__(message)
        self.message = message
        self.status = status


def resolve_timezone(*names):
    """The first valid IANA zone among `names`, else UTC."""
    for name in names:
        if not name:
            continue
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return ZoneInfo("UTC")


def run_chat(user, message, history, tz):
    """Send `message` to Gemini with `history` (oldest first) and return the reply text."""
    if not settings.GEMINI_API_KEY:
        raise ChatError("The assistant isn't configured (GEMINI_API_KEY is not set).", status=503)
    try:
        from google import genai
        from google.genai import errors, types
    except ImportError:
        raise ChatError("The assistant isn't available (google-genai is not installed).", status=503)

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    config = types.GenerateContentConfig(
        system_instruction=_system_instruction(user, tz),
        tools=[_tool(types)],
        # We run the tools ourselves below so they stay scoped to this user.
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )

    contents = [
        types.Content(role=m.role, parts=[types.Part.from_text(text=m.content)]) for m in history
    ]
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))

    try:
        for _ in range(MAX_TOOL_ROUNDS + 1):
            response = client.models.generate_content(
                model=settings.GEMINI_MODEL, contents=contents, config=config
            )
            calls = response.function_calls
            if not calls:
                reply = (response.text or "").strip()
                return reply or "Sorry, I couldn't come up with an answer. Try rephrasing?"

            # Echo the model's turn back (it carries the calls and any thought
            # signatures Gemini needs), then answer every call it made.
            contents.append(response.candidates[0].content)
            contents.append(
                types.Content(
                    role="user",
                    parts=[
                        types.Part.from_function_response(
                            name=call.name, response=call_tool(user, tz, call.name, call.args or {})
                        )
                        for call in calls
                    ],
                )
            )
    except errors.APIError as error:
        logger.exception("Gemini API error")
        raise ChatError(f"The assistant is unavailable right now ({error.code}).")

    raise ChatError("The assistant made too many data lookups. Try a more specific question.")


def _system_instruction(user, tz):
    now = timezone.now().astimezone(tz)
    return (
        "You are a friendly, concise assistant inside a calendar app.\n"
        f"The user's name is {user.display_name or user.email}.\n"
        f"The current date and time is {now:%A, %B %d, %Y, %H:%M} in the user's "
        f"time zone, {tz.key}.\n\n"
        "When a question depends on the user's calendars or events, look them up "
        "with the tools instead of guessing, and don't ask the user to paste their "
        "schedule. Resolve relative dates (today, tomorrow, next week, this "
        "weekend) in the user's time zone yourself; weeks start on Monday. Pass "
        "dates to the tools as ISO 8601 (YYYY-MM-DD or YYYY-MM-DDTHH:MM). Tool "
        "results give times in the user's time zone.\n\n"
        "Events with an `rrule` repeat; the tools return the series once, with "
        "its first occurrence, so work out later occurrences from the rule.\n\n"
        "You can only read the calendar, not create, change or delete events. If "
        "asked to, explain that they can do it from the Calendar screen.\n\n"
        "Reply in plain text without Markdown (no asterisks or headings). Use "
        "short lines and '- ' bullets for lists, and format times in a friendly "
        "way, e.g. 'Tue, Dec 2, 3:00-4:00 PM'."
    )


def _tool(types):
    return types.Tool(
        function_declarations=[
            types.FunctionDeclaration(
                name="list_calendars",
                description="List the user's calendars (id, name, description, color, time zone).",
            ),
            types.FunctionDeclaration(
                name="list_events",
                description=(
                    "List the user's events that overlap a time range, soonest first. "
                    "Defaults to the next 30 days. Recurring series that started before "
                    "the range end are included so their rules can be checked."
                ),
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "start": types.Schema(
                            type=types.Type.STRING,
                            description="Range start, ISO 8601 date or date-time in the user's time zone. Defaults to now.",
                        ),
                        "end": types.Schema(
                            type=types.Type.STRING,
                            description=(
                                "Range end, ISO 8601. A bare date includes that whole day. "
                                "Defaults to 30 days after start."
                            ),
                        ),
                        "calendar_id": types.Schema(
                            type=types.Type.INTEGER,
                            description="Only events in this calendar (ids come from list_calendars).",
                        ),
                        "search": types.Schema(
                            type=types.Type.STRING,
                            description="Only events whose title, description or location contains this text.",
                        ),
                        "limit": types.Schema(
                            type=types.Type.INTEGER,
                            description=f"Maximum events to return (1-{MAX_EVENTS}, default 50).",
                        ),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="get_event",
                description="Get every detail of one event by id, including description, URL and recurrence.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"event_id": types.Schema(type=types.Type.INTEGER)},
                    required=["event_id"],
                ),
            ),
        ]
    )


# --- Tools -----------------------------------------------------------------
# Each returns a JSON-serializable dict. Errors are returned to the model as
# {"error": ...} so it can correct itself (e.g. fix a malformed date).


def call_tool(user, tz, name, args):
    try:
        if name == "list_calendars":
            return list_calendars(user)
        if name == "list_events":
            return list_events(
                user,
                tz,
                start=args.get("start"),
                end=args.get("end"),
                calendar_id=_int_or_none(args.get("calendar_id")),
                search=args.get("search"),
                limit=_int_or_none(args.get("limit")) or 50,
            )
        if name == "get_event":
            return get_event(user, tz, _int_or_none(args.get("event_id")))
        return {"error": f"Unknown tool {name!r}."}
    except ValueError as error:
        return {"error": str(error)}


def list_calendars(user):
    calendars = Calendar.objects.filter(owner=user).order_by("name")
    return {
        "calendars": [
            {
                "id": c.id,
                "name": c.name,
                "description": c.description,
                "color": c.color,
                "timezone": c.timezone,
            }
            for c in calendars
        ]
    }


def list_events(user, tz, start=None, end=None, calendar_id=None, search=None, limit=50):
    start_dt = _parse_moment(start, tz) if start else timezone.now()
    end_dt = _parse_moment(end, tz, is_end=True) if end else start_dt + DEFAULT_WINDOW
    if end_dt <= start_dt:
        raise ValueError("end must be after start.")
    limit = max(1, min(limit, MAX_EVENTS))

    is_recurring = Q(rrule__isnull=False) & ~Q(rrule="")
    events = (
        Event.objects.filter(calendar__owner=user, dtstart__lt=end_dt)
        .filter(
            Q(dtend__gt=start_dt)
            # No dtend: a point in time, or dtstart + duration. Narrow in the
            # database, then check exactly below.
            | Q(dtend__isnull=True, dtstart__gte=start_dt - timedelta(days=31))
            | is_recurring
        )
        .select_related("calendar")
        .order_by("dtstart")
    )
    if calendar_id is not None:
        events = events.filter(calendar_id=calendar_id)
    if search:
        events = events.filter(
            Q(summary__icontains=search)
            | Q(description__icontains=search)
            | Q(location__icontains=search)
        )

    matched = []
    truncated = False
    for event in events.iterator():
        if not (event.rrule or _effective_end(event) > start_dt or event.dtstart >= start_dt):
            continue
        if len(matched) == limit:
            truncated = True
            break
        matched.append(_event_summary(event, tz))

    return {
        "range": {"start": _local(start_dt, tz), "end": _local(end_dt, tz)},
        "events": matched,
        "truncated": truncated,
    }


def get_event(user, tz, event_id):
    if event_id is None:
        raise ValueError("event_id is required.")
    event = (
        Event.objects.filter(calendar__owner=user, pk=event_id).select_related("calendar").first()
    )
    if event is None:
        return {"error": f"No event with id {event_id}."}
    return {
        **_event_summary(event, tz),
        "description": event.description,
        "url": event.url,
        "timezone": event.timezone,
        "rdate": event.rdate,
        "exdate": event.exdate,
        "transparency": event.transp,
        "classification": event.classification,
        "priority": event.priority,
    }


# --- Helpers ---------------------------------------------------------------


def _event_summary(event, tz):
    return {
        "id": event.id,
        "summary": event.summary,
        "calendar_id": event.calendar_id,
        "calendar": event.calendar.name,
        "start": _local(event.dtstart, tz),
        "end": _local(_effective_end(event), tz) if (event.dtend or event.duration) else None,
        "all_day": event.is_all_day,
        "location": event.location,
        "status": event.status,
        "rrule": event.rrule or None,
        "categories": event.categories,
    }


def _effective_end(event):
    if event.dtend:
        return event.dtend
    if event.duration:
        return event.dtstart + event.duration
    return event.dtstart


def _parse_moment(value, tz, is_end=False):
    """Parse an ISO 8601 date or date-time; naive values are in `tz`.

    A bare date means the start of that day, or for a range end, the end of
    it (so end="2026-12-07" includes all of Dec 7).
    """
    value = str(value).strip()
    day = parse_date(value)
    if day is not None:
        moment = datetime.combine(day + timedelta(days=1) if is_end else day, time.min)
    else:
        try:
            moment = parse_datetime(value)
        except ValueError:
            moment = None
        if moment is None:
            raise ValueError(f"Couldn't parse {value!r}; use YYYY-MM-DD or YYYY-MM-DDTHH:MM.")
    if timezone.is_naive(moment):
        moment = moment.replace(tzinfo=tz)
    return moment


def _local(moment, tz):
    return moment.astimezone(tz).isoformat(timespec="minutes")


def _int_or_none(value):
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"Expected an integer, got {value!r}.")
