from dataclasses import dataclass

from .errors import InvalidRecord


@dataclass(frozen=True)
class Participant:
    participant_id: int
    name: str
    contact_info: str

    @classmethod
    def from_row(cls, row):
        if row["type"] != cls.role:
            raise InvalidRecord(f"Choose a participant with the {cls.role} type.")
        return cls(row["id"], row["name"], row["contact_info"])
