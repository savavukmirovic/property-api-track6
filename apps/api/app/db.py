from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.settings import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(settings.database_url, pool_pre_ping=True)


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def begin_snapshot(session: AsyncSession) -> None:
    """Start the session's transaction as one read-only snapshot (REPEATABLE READ).

    Every read until the transaction ends sees the database as of the first one, so rows
    read from several tables agree with each other even while a fetch rewrites them. Call it
    before the session's first statement; the pool resets the connection afterwards.
    """
    await session.connection(
        execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True}
    )
