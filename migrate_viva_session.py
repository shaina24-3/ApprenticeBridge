"""
Migration: add missing columns to viva_sessions table.

Reads DATABASE_URL from .env in the same directory.
Requires psycopg (psycopg3) which is already installed in venv311.
"""

import os
import re

# --- Read DATABASE_URL from .env without external dependencies ---
env_path = os.path.join(os.path.dirname(__file__), ".env")
database_url = None
with open(env_path, encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() == "DATABASE_URL":
            database_url = value.strip()
            break

if not database_url:
    raise RuntimeError("DATABASE_URL not found in .env")

# Strip SQLAlchemy dialect prefix so psycopg3 gets a plain DSN.
# e.g. "postgresql+psycopg://user:pass@host/db" -> "postgresql://user:pass@host/db"
plain_dsn = re.sub(r"^postgresql\+psycopg://", "postgresql://", database_url)

import psycopg

statements = [
    "ALTER TABLE viva_sessions ADD COLUMN IF NOT EXISTS duration_minutes INTEGER;",
    "ALTER TABLE viva_sessions ADD COLUMN IF NOT EXISTS interview_instructions TEXT;",
    "ALTER TABLE viva_sessions ADD COLUMN IF NOT EXISTS employer_message TEXT;",
    "ALTER TABLE viva_sessions ADD COLUMN IF NOT EXISTS candidate_response VARCHAR(32);",
    "ALTER TABLE viva_sessions ADD COLUMN IF NOT EXISTS candidate_responded_at TIMESTAMP WITH TIME ZONE;",
]

with psycopg.connect(plain_dsn) as conn:
    with conn.cursor() as cur:
        for sql in statements:
            cur.execute(sql)
    conn.commit()

print("Migration complete.")
