from alembic import context

from app import db
from app.db import Base
from app import models  # noqa: F401  (register tables)

target_metadata = Base.metadata


def run_migrations_online():
    with db.engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata,
                          render_as_batch=True, compare_type=True)  # batch = SQLite-safe ALTERs
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
