from sqlalchemy import create_engine, event

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS deployment (id INTEGER PRIMARY KEY CHECK(id=1), identity TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS sessions (
        id TEXT PRIMARY KEY, device TEXT NOT NULL, metadata TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS batches (
        id TEXT NOT NULL UNIQUE, session TEXT NOT NULL REFERENCES sessions(id),
        seq INTEGER NOT NULL, body TEXT NOT NULL, received TEXT NOT NULL,
        start TEXT NOT NULL, end TEXT NOT NULL, summary TEXT NOT NULL,
        PRIMARY KEY(session, seq)
    )""",
    """CREATE TABLE IF NOT EXISTS windows (
        ordinal INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
        session TEXT NOT NULL REFERENCES sessions(id), first_seq INTEGER NOT NULL,
        start TEXT NOT NULL, end TEXT NOT NULL, complete INTEGER NOT NULL,
        UNIQUE(session, first_seq)
    )""",
    """CREATE TABLE IF NOT EXISTS predictions (
        ordinal INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
        window_id TEXT NOT NULL REFERENCES windows(id), version TEXT NOT NULL,
        body TEXT NOT NULL, received TEXT NOT NULL, UNIQUE(window_id, version)
    )""",
    "CREATE INDEX IF NOT EXISTS sessions_device ON sessions(device)",
    "CREATE INDEX IF NOT EXISTS batches_start ON batches(session,start)",
)


def open_store(path, identity):
    engine = create_engine("sqlite:///" + str(path))

    @event.listens_for(engine, "connect")
    def configure(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=5000")

    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA journal_mode=WAL")
        for statement in SCHEMA:
            connection.exec_driver_sql(statement)
        connection.exec_driver_sql("INSERT OR IGNORE INTO deployment VALUES (1,?)", (identity,))
        if connection.exec_driver_sql("SELECT identity FROM deployment WHERE id=1").scalar_one() != identity:
            raise RuntimeError("Use a separate database for each device, user and source")
    return engine
