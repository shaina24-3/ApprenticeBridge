import sys; sys.path.insert(0, '.')
from app.database import engine
from sqlalchemy import text

with engine.connect() as conn:
    # Add duration_minutes and max_attempts to assessments
    for col, definition in [
        ('duration_minutes', 'INTEGER NOT NULL DEFAULT 30'),
        ('max_attempts',     'INTEGER NOT NULL DEFAULT 3'),
    ]:
        try:
            conn.execute(text(f'ALTER TABLE assessments ADD COLUMN {col} {definition}'))
            print(f'Added assessments.{col}')
        except Exception as e:
            print(f'assessments.{col}: {str(e)[:70]}')

    # Expand assessment_attempts
    cols = [
        ('attempt_number',     'INTEGER NOT NULL DEFAULT 1'),
        ('started_at',         'TIMESTAMP'),
        ('time_taken_seconds', 'INTEGER'),
        ('violation_count',    'INTEGER NOT NULL DEFAULT 0'),
        ('is_flagged',         'BOOLEAN NOT NULL DEFAULT FALSE'),
        ('flagged_reason',     'TEXT'),
        ('auto_submitted',     'BOOLEAN NOT NULL DEFAULT FALSE'),
        ('answers_json',       'TEXT'),
        ('employer_reviewed',  'BOOLEAN NOT NULL DEFAULT FALSE'),
        ('employer_verdict',   'VARCHAR(20)'),
    ]
    for col, definition in cols:
        try:
            conn.execute(text(f'ALTER TABLE assessment_attempts ADD COLUMN {col} {definition}'))
            print(f'Added assessment_attempts.{col}')
        except Exception as e:
            print(f'assessment_attempts.{col}: {str(e)[:70]}')

    # Create assessment_violations table
    try:
        conn.execute(text('''
            CREATE TABLE IF NOT EXISTS assessment_violations (
                id SERIAL PRIMARY KEY,
                attempt_id INTEGER NOT NULL REFERENCES assessment_attempts(id) ON DELETE CASCADE,
                violation_type VARCHAR(60) NOT NULL,
                violation_level INTEGER NOT NULL,
                recorded_at TIMESTAMP NOT NULL DEFAULT NOW(),
                details TEXT
            )
        '''))
        print('Created assessment_violations')
    except Exception as e:
        print('assessment_violations:', str(e)[:80])

    # Create assessment_saved_answers table (periodic save)
    try:
        conn.execute(text('''
            CREATE TABLE IF NOT EXISTS assessment_saved_answers (
                id SERIAL PRIMARY KEY,
                assessment_id INTEGER NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
                candidate_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                answers_json TEXT NOT NULL,
                saved_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_saved_answers UNIQUE (assessment_id, candidate_id)
            )
        '''))
        print('Created assessment_saved_answers')
    except Exception as e:
        print('assessment_saved_answers:', str(e)[:80])

    conn.commit()
print('Migration complete.')
