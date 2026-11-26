import os

import psycopg
from psycopg.rows import dict_row

DbRow = dict[str, object]
DbConnection = psycopg.Connection[DbRow]


def conn() -> DbConnection:
    """Use as `with conn() as c:` - commits on success, rolls back on error, then closes."""
    connection = psycopg.Connection[DbRow].connect(
        os.environ["DATABASE_URL"], row_factory=dict_row
    )
    return connection


def audit(
    connection: DbConnection,
    actor: str,
    action: str,
    entity: str,
    entity_id: int,
    detail: str = "",
) -> None:
    connection.execute(
        "INSERT INTO audit_log (actor, action, entity, entity_id, detail) VALUES (%s,%s,%s,%s,%s)",
        (actor, action, entity, entity_id, detail),
    )
