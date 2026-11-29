"""Seat limits and registration availability."""

from dataclasses import dataclass

from .errors import InvalidRecord

MAX_VENUE_CAPACITY = 1000


@dataclass(frozen=True)
class EventCapacity:
    limit: int
    active: int

    @property
    def remaining(self):
        return max(0, self.limit - self.active)

    @classmethod
    def for_event(cls, connection, event_id, limit):
        """Read seat usage; callers reserving seats must hold a write transaction.

        The Flask write route starts BEGIN IMMEDIATE before validation and keeps
        that lock through insertion and commit, including across WSGI workers.
        """
        active = connection.execute(
            "SELECT COUNT(*) FROM registrations WHERE event_id = ? AND status = 'Active'",
            (event_id,),
        ).fetchone()[0]
        return cls(limit, active)

    def require_seat(self):
        if not self.remaining:
            raise InvalidRecord("This event is full.", 409)

    def require_valid_limit(self):
        if self.limit < self.active:
            raise InvalidRecord("Capacity cannot be below the number of active registrations.", 409)
