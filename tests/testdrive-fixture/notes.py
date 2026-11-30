"""Tiny notes CLI: add and list notes stored in SQLite."""
import sqlite3
import sys

DB_PATH = "notes.db"


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, text TEXT NOT NULL)")
    return conn


def add_note(text):
    with connect() as conn:
        conn.execute("INSERT INTO notes (text) VALUES (?)", (text,))


def list_notes():
    with connect() as conn:
        return conn.execute("SELECT id, text FROM notes ORDER BY id").fetchall()


def main(argv):
    if len(argv) < 2 or argv[1] not in ("add", "list"):
        print("usage: notes.py add <text> | list")
        return 1
    if argv[1] == "add":
        if len(argv) < 3:
            print("error: missing note text")
            return 1
        add_note(" ".join(argv[2:]))
        print("added")
    else:
        for note_id, text in list_notes():
            print(f"{note_id}: {text}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
