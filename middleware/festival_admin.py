from dataclasses import dataclass
from datetime import datetime

from .errors import InvalidRecord
from .event_capacity import EventCapacity

@dataclass
class FestivalAdmin:
    id: int
    name: str
    email:str

    @classmethod
    def from_row(cls, row):
        return cls(
            id = row["id"],
            name = row["name"],
            email = row["email"]
        )

    def update_details(self, name, email):
        self.name = name
        self.email = email

    @staticmethod
    def create_festival(connection, festival):
        return connection.execute(
            "INSERT INTO festivals (name, start_date, end_date) VALUES (:name, :start_date, :end_date)",
            festival.to_record(),
        ).lastrowid

    @staticmethod
    def update_festival(connection, festival):
        events = connection.execute(
            "SELECT starts_at, ends_at FROM events WHERE festival_id = ? AND status = 'Scheduled'",
            (festival.id,),
        )
        for event in events:
            festival.require_event_dates(datetime.fromisoformat(event["starts_at"]),
                                         datetime.fromisoformat(event["ends_at"]))
        connection.execute(
            "UPDATE festivals SET name = :name, start_date = :start_date, end_date = :end_date "
            "WHERE id = :id",
            {**festival.to_record(), "id": festival.id},
        )

    @staticmethod
    def assign_venue(event, venue):
        if not venue.can_hold(event.capacity):
            raise InvalidRecord("Event capacity cannot exceed the venue capacity.")
        event.venue_id = venue.venue_id

    @classmethod
    def validate_schedule(cls, connection, event, festival, venue, assignments):
        festival.require_event_dates(event.starts_at, event.ends_at)
        cls.assign_venue(event, venue)
        EventCapacity.for_event(connection, event.event_id, event.capacity).require_valid_limit()
        if event.status != "Scheduled":
            return

        interval = (
            event.event_id, event.ends_at.isoformat(timespec="seconds"),
            event.starts_at.isoformat(timespec="seconds"),
        )
        if connection.execute(
            """
            SELECT 1 FROM events
            WHERE venue_id = ? AND status = 'Scheduled' AND id IS NOT ?
              AND starts_at < ? AND ends_at > ?
            """,
            (venue.venue_id, *interval),
        ).fetchone():
            raise InvalidRecord("The venue already has a scheduled event during that time.", 409)

        for person in assignments:
            if connection.execute(
                """
                SELECT 1 FROM event_assignments AS assignment
                JOIN events ON events.id = assignment.event_id
                WHERE assignment.participant_id = ? AND events.status = 'Scheduled'
                  AND events.id IS NOT ? AND events.starts_at < ? AND events.ends_at > ?
                """,
                (person.participant_id, *interval),
            ).fetchone():
                raise InvalidRecord(f"{person.name} already has an assignment during that time.", 409)

    @classmethod
    def create_event(cls, connection, event, festival, venue, assignments):
        cls.validate_schedule(connection, event, festival, venue, assignments)
        event.event_id = connection.execute(
            """
            INSERT INTO events (festival_id, venue_id, title, description, starts_at, ends_at, capacity)
            VALUES (:festival_id, :venue_id, :title, :description, :starts_at, :ends_at, :capacity)
            """,
            event.to_record(),
        ).lastrowid
        cls.save_assignments(connection, event.event_id, assignments)

    @classmethod
    def update_event(cls, connection, event, festival, venue, assignments):
        cls.validate_schedule(connection, event, festival, venue, assignments)
        connection.execute(
            """
            UPDATE events SET festival_id = :festival_id, venue_id = :venue_id,
                title = :title, description = :description, starts_at = :starts_at,
                ends_at = :ends_at, capacity = :capacity WHERE id = :id
            """,
            {**event.to_record(), "id": event.event_id},
        )
        cls.save_assignments(connection, event.event_id, assignments)

    @staticmethod
    def save_assignments(connection, event_id, assignments):
        connection.execute("DELETE FROM event_assignments WHERE event_id = ?", (event_id,))
        connection.executemany(
            "INSERT INTO event_assignments (event_id, participant_id, role) VALUES (?, ?, ?)",
            ((event_id, person.participant_id, person.role) for person in assignments),
        )

    @staticmethod
    def cancel_event(connection, event):
        event.cancel()
        connection.execute("UPDATE events SET status = ? WHERE id = ?", (event.status, event.event_id))
        connection.execute("UPDATE registrations SET status = 'Cancelled' WHERE event_id = ?", (event.event_id,))
