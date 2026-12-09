"""Validate workspace requests and persist records."""

from collections import Counter
from datetime import date, datetime

from db import TABLES

from .errors import InvalidRecord
from .event import Event
from .event_capacity import EventCapacity, MAX_VENUE_CAPACITY
from .festival import Festival
from .festival_admin import FestivalAdmin
from .speaker import Speaker
from .venue import Venue
from .volunteer import Volunteer

ASSIGNMENT_TYPES = {"speaker_id": Speaker, "volunteer_id": Volunteer}
PARTICIPANT_TYPES = {"Student", "Professional", Speaker.role, Volunteer.role}
MAX_SQLITE_ID = 2**63 - 1


def read_state(connection):
    state = {
        table: [dict(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY id")]
        for table in TABLES
    }
    active = Counter(row["event_id"] for row in state["registrations"] if row["status"] == "Active")
    assignments = {
        (row["event_id"], row["role"]): row["participant_id"]
        for row in connection.execute("SELECT event_id, role, participant_id FROM event_assignments")
    }
    venues = {row["id"]: row["capacity"] for row in state["venues"]}
    for event in state["events"]:
        capacity = EventCapacity(min(event["capacity"], venues[event["venue_id"]]), active[event["id"]])
        event["active_registrations"] = capacity.active
        event["remaining_capacity"] = capacity.remaining if event["status"] == "Scheduled" else 0
        for field, participant_type in ASSIGNMENT_TYPES.items():
            event[field] = assignments.get((event["id"], participant_type.role))
    state["max_venue_capacity"] = MAX_VENUE_CAPACITY
    return state


def text(payload, key, label, limit=200):
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise InvalidRecord(f"Enter {label} of up to {limit} characters.")
    return value.strip()


def integer(payload, key, label, maximum=MAX_SQLITE_ID):
    value = payload.get(key)
    if type(value) is not int or not 1 <= value <= maximum:
        raise InvalidRecord(f"Choose a valid {label}." if key.endswith("_id")
                            else f"Enter a whole-number {label} from 1 to {maximum}.")
    return value


def timestamp(payload, key, label):
    value = payload.get(key)
    for pattern in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            parsed = datetime.strptime(value, pattern)
        except (TypeError, ValueError):
            continue
        if parsed.strftime(pattern) == value:
            return parsed
    raise InvalidRecord(f"Enter a valid {label} in Cleveland local time.")


def get_record(connection, table, record_id, label):
    if record_id > MAX_SQLITE_ID:
        raise InvalidRecord(f"{label} was not found.", 404)
    row = connection.execute(f"SELECT * FROM {table} WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        raise InvalidRecord(f"{label} was not found.", 404)
    return row


def calendar_date(payload, key, label):
    value = payload.get(key)
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return value
    except (TypeError, ValueError):
        pass
    raise InvalidRecord(f"Enter a valid {label} in YYYY-MM-DD format.")


def venue_values(connection, payload, existing):
    name = text(payload, "name", "a venue name")
    capacity = integer(payload, "capacity", "venue capacity", MAX_VENUE_CAPACITY)
    other_names = connection.execute("SELECT name FROM venues WHERE id IS NOT ?",
                                     (existing["id"] if existing else None,))
    if any(row["name"].strip().casefold() == name.casefold() for row in other_names):
        raise InvalidRecord("A venue with that name already exists.", 409)
    if existing and connection.execute(
        "SELECT 1 FROM events WHERE venue_id = ? AND status = 'Scheduled' AND capacity > ?",
        (existing["id"], capacity),
    ).fetchone():
        raise InvalidRecord("Capacity is below that of a scheduled event at this venue.")
    return {"name": name, "capacity": capacity}


def participant_values(connection, payload, existing):
    participant_type = text(payload, "type", "a participant type")
    if participant_type not in PARTICIPANT_TYPES:
        raise InvalidRecord("Choose a valid participant type.")
    if existing and existing["type"] != participant_type and connection.execute(
        "SELECT 1 FROM event_assignments WHERE participant_id = ?", (existing["id"],)
    ).fetchone():
        raise InvalidRecord("Remove this participant's event assignments before changing their type.", 409)
    return {
        "name": text(payload, "name", "a participant name"),
        "contact_info": text(payload, "contact_info", "contact information"),
        "type": participant_type,
    }


def save_festival(connection, payload, existing):
    start = calendar_date(payload, "start_date", "festival start date")
    end = calendar_date(payload, "end_date", "festival end date")
    name = text(payload, "name", "a festival name")
    festival = Festival.from_row(existing) if existing else Festival(None, name, start, end)
    if not festival.update_details(name, start, end):
        raise InvalidRecord("The festival must end on or after its start date.")
    if existing:
        FestivalAdmin.update_festival(connection, festival)
    else:
        FestivalAdmin.create_festival(connection, festival)


def event_assignments(connection, payload, event_id):
    current = dict(connection.execute(
        "SELECT role, participant_id FROM event_assignments WHERE event_id = ?", (event_id,)
    ).fetchall())
    assignments = []
    for field, participant_type in ASSIGNMENT_TYPES.items():
        participant_id = current.get(participant_type.role)
        if field in payload:
            participant_id = (None if payload[field] is None
                              else integer(payload, field, participant_type.role.lower()))
        if participant_id is not None:
            row = get_record(connection, "participants", participant_id, "Participant")
            assignments.append(participant_type.from_row(row))
    return assignments


def save_event(connection, payload, existing):
    if payload == {"status": "Cancelled"} and existing:
        FestivalAdmin.cancel_event(connection, Event.from_row(existing))
        return

    venue = Venue.from_row(get_record(connection, "venues", integer(payload, "venue_id", "venue"), "Venue"))
    if "festival_id" in payload:
        festival_id = integer(payload, "festival_id", "festival")
        if existing and festival_id != existing["festival_id"]:
            raise InvalidRecord("The event must stay with its original festival.")
        festival_row = get_record(connection, "festivals", festival_id, "Festival")
    elif existing:
        festival_row = get_record(connection, "festivals", existing["festival_id"], "Festival")
    else:
        festival_row = connection.execute("SELECT * FROM festivals ORDER BY id LIMIT 1").fetchone()
    if festival_row is None:
        raise InvalidRecord("Create a festival before adding events.", 409)
    festival = Festival.from_row(festival_row)

    details = {
        "title": text(payload, "title", "an event title"),
        "description": text(payload, "description", "an event description", 2000),
        "starts_at": timestamp(payload, "starts_at", "start date and time"),
        "ends_at": timestamp(payload, "ends_at", "end date and time"),
        "capacity": integer(payload, "capacity", "event capacity", MAX_VENUE_CAPACITY),
    }
    event = (Event.from_row(existing) if existing
             else Event(None, festival.id, venue.venue_id, **details))
    event.update_details(**details)
    assignments = event_assignments(connection, payload, event.event_id)
    if existing:
        FestivalAdmin.update_event(connection, event, festival, venue, assignments)
    else:
        FestivalAdmin.create_event(connection, event, festival, venue, assignments)


def registration_values(connection, payload, _existing):
    participant_id = integer(payload, "participant_id", "participant")
    event_id = integer(payload, "event_id", "event")
    get_record(connection, "participants", participant_id, "Participant")
    event = get_record(connection, "events", event_id, "Event")
    if event["status"] != "Scheduled":
        raise InvalidRecord("Choose a scheduled event.")
    if connection.execute(
        "SELECT 1 FROM registrations WHERE participant_id = ? AND event_id = ? AND status = 'Active'",
        (participant_id, event_id),
    ).fetchone():
        raise InvalidRecord("This participant is already registered for the event.", 409)
    venue = get_record(connection, "venues", event["venue_id"], "Venue")
    limit = min(event["capacity"], venue["capacity"])
    EventCapacity.for_event(connection, event_id, limit).require_seat()
    return {"participant_id": participant_id, "event_id": event_id, "festival_id": event["festival_id"]}


VALIDATORS = {
    "venues": venue_values,
    "participants": participant_values,
    "registrations": registration_values,
}


def save_record(connection, table, record_id, payload):
    """Use fixed table and column names; bind values as SQL parameters."""
    existing = get_record(connection, table, record_id, "Record") if record_id is not None else None
    if table == "festivals":
        return save_festival(connection, payload, existing)
    if table == "events":
        return save_event(connection, payload, existing)
    values = VALIDATORS[table](connection, payload, existing)
    if existing is None:
        placeholders = ", ".join("?" for _ in values)
        connection.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({placeholders})",
                           tuple(values.values()))
    else:
        assignments = ", ".join(f"{column} = ?" for column in values)
        connection.execute(f"UPDATE {table} SET {assignments} WHERE id = ?",
                           (*values.values(), record_id))
