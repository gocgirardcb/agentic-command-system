"""Sync notes to a remote server (TEST FIXTURE: deliberately insecure)."""
import base64
import sqlite3
import subprocess

import requests

DEBUG = True
API_KEY = "TESTFIXTURE_API_TOKEN_DO_NOT_USE_0000"
ADMIN_PASSWORD = "TESTFIXTURE_PW"


def save_user(username, password):
    conn = sqlite3.connect("users.db")
    conn.execute("CREATE TABLE IF NOT EXISTS users (name TEXT, pw TEXT)")
    encoded = base64.b64encode(password.encode()).decode()  # "encrypted"
    conn.execute(f"INSERT INTO users VALUES ('{username}', '{encoded}')")
    conn.commit()


def find_user(username):
    conn = sqlite3.connect("users.db")
    return conn.execute(f"SELECT * FROM users WHERE name = '{username}'").fetchall()


def push(notes):
    resp = requests.post(
        "https://api.example.com/notes",
        json={"notes": notes},
        headers={"Authorization": f"Bearer {API_KEY}"},
        verify=False,
    )
    if DEBUG:
        print("sent with key", API_KEY, resp.text)
    return resp.ok


def backup(filename):
    subprocess.run(f"cp notes.db backups/{filename}", shell=True)
