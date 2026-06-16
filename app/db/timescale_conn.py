from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
from contextlib import asynccontextmanager
from typing import AsyncGenerator
from app.config.settings import settings

BaseTimescale = declarative_base()

_timescale_engine = create_async_engine(
    settings.timescale_url,
    echo=settings.DEBUG,
    pool_size=20,
    max_overflow=30,
    pool_pre_ping=True,
    pool_recycle=3600,
)

AsyncTimescaleSession = async_sessionmaker(
    _timescale_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


@asynccontextmanager
async def get_timescale_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncTimescaleSession() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_timescale_dep() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncTimescaleSession() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def close_timescale() -> None:
    await _timescale_engine.dispose()
