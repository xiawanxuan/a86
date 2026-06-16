from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
from contextlib import asynccontextmanager
from typing import AsyncGenerator
from app.config.settings import settings

BaseMySQL = declarative_base()

_mysql_engine = create_async_engine(
    settings.mysql_url,
    echo=settings.DEBUG,
    pool_size=15,
    max_overflow=20,
    pool_pre_ping=True,
    pool_recycle=3600,
)

AsyncMySQLSession = async_sessionmaker(
    _mysql_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


@asynccontextmanager
async def get_mysql_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncMySQLSession() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_mysql_dep() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncMySQLSession() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def close_mysql() -> None:
    await _mysql_engine.dispose()
