"""Add fictional Sprint 6 demo data to the app's configured database.

From the project directory, in the app's virtual environment:
    python seed_sample_data.py
Safe to rerun: the named sample festival is added only once.
"""

FESTIVAL_NAME = "CLE TechFest - Sprint 6 Sample"
START_DATE = "2026-12-12"
END_DATE = "2026-12-13"


def seed(connection):
    """Add one complete sample dataset atomically, preserving existing records."""
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute(
            "SELECT id FROM festivals WHERE name = ? AND start_date = ? AND end_date = ?",
            (FESTIVAL_NAME, START_DATE, END_DATE),
        ).fetchone():
            return False

        venues = {}
        for name, capacity in (("Sample Main Hall", 100), ("Sample Robotics Lab", 30),
                               ("Sample Small Studio", 10)):
            if any(row[0].strip().casefold() == name.casefold()
                   for row in connection.execute("SELECT name FROM venues")):
                raise ValueError(f"Venue {name!r} already exists. No sample data was added.")
            venues[name] = connection.execute(
                "INSERT INTO venues (name, capacity) VALUES (?, ?)", (name, capacity),
            ).lastrowid

        festival = connection.execute(
            "INSERT INTO festivals (name, start_date, end_date) VALUES (?, ?, ?)",
            (FESTIVAL_NAME, START_DATE, END_DATE),
        ).lastrowid
        people = {}
        for name, role in (("Alex Sample", "Student"), ("Jordan Sample", "Professional"),
                           ("Casey Sample", "Student"), ("Morgan Sample", "Professional"),
                           ("Taylor Speaker", "Speaker"), ("Riley Speaker", "Speaker"),
                           ("Avery Volunteer", "Volunteer"), ("Quinn Volunteer", "Volunteer")):
            people[name] = connection.execute(
                "INSERT INTO participants (name, contact_info, type) VALUES (?, ?, ?)",
                (name, name.lower().replace(" ", ".") + "@example.com", role),
            ).lastrowid

        events = {}
        samples = [
            ("Welcome to CLE TechFest", "Meet the organizers and explore the festival schedule.",
             "Sample Main Hall", "2026-12-12", "09:00", "10:00", 40, "Taylor Speaker", "Avery Volunteer"),
            ("Robotics Workshop", "Build and program a small demonstration robot.",
             "Sample Robotics Lab", "2026-12-12", "10:00", "11:00", 20, "Riley Speaker", "Quinn Volunteer"),
            ("Full Event - Capacity Test", "Two seats, both reserved. Another registration should be rejected.",
             "Sample Small Studio", "2026-12-12", "11:00", "12:00", 2, "Taylor Speaker", "Avery Volunteer"),
            ("Last Seat - Capacity Test", "Two seats with one reserved. Only one more registration can succeed.",
             "Sample Small Studio", "2026-12-12", "13:00", "14:00", 2, "Riley Speaker", "Quinn Volunteer"),
            ("Web Development Basics", "Create an accessible page using HTML, CSS, and JavaScript.",
             "Sample Main Hall", "2026-12-13", "10:00", "11:00", 30, "Taylor Speaker", "Avery Volunteer"),
            ("Cybersecurity Q&A", "Discuss passwords, phishing, and everyday online security.",
             "Sample Robotics Lab", "2026-12-13", "11:00", "12:00", 25, "Riley Speaker", "Quinn Volunteer"),
        ]
        for title, description, venue, day, start, end, capacity, speaker, volunteer in samples:
            event = connection.execute(
                "INSERT INTO events (festival_id, venue_id, title, description, starts_at, ends_at, capacity) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (festival, venues[venue], title, description, f"{day}T{start}:00", f"{day}T{end}:00", capacity),
            ).lastrowid
            events[title] = event
            connection.executemany(
                "INSERT INTO event_assignments (event_id, participant_id, role) VALUES (?, ?, ?)",
                [(event, people[speaker], "Speaker"), (event, people[volunteer], "Volunteer")],
            )
        for title, name in (("Welcome to CLE TechFest", "Alex Sample"),
                            ("Robotics Workshop", "Jordan Sample"),
                            ("Full Event - Capacity Test", "Alex Sample"),
                            ("Full Event - Capacity Test", "Jordan Sample"),
                            ("Last Seat - Capacity Test", "Casey Sample")):
            connection.execute(
                "INSERT INTO registrations (participant_id, festival_id, event_id) VALUES (?, ?, ?)",
                (people[name], festival, events[title]),
            )
    return True


if __name__ == "__main__":
    from app import app
    import db

    with app.app_context():
        db.require_initialized()
        print(f"Database: {app.config['DATABASE']}")
        added = seed(db.get_db())
        print("Added 1 festival, 3 venues, 6 events, 8 participants, 12 assignments, and 5 registrations."
              if added else "Sample festival already exists; nothing changed.")
