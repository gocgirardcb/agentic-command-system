"""Print a summary of notes (contains a bug for the debugger test)."""
from notes import list_notes


def summary():
    notes = list_notes()
    total_chars = sum(len(text) for _, text in notes)
    average = total_chars / len(notes)
    return f"{len(notes)} notes, average length {average:.1f}"


if __name__ == "__main__":
    print(summary())
