from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import JobRun


async def claim(session: AsyncSession, job: str, key: str) -> bool:
    """Отмечает запуск задачи; False — уже выполнялась (идемпотентность, SPEC 10)."""
    stmt = (
        insert(JobRun)
        .values(job=job, key=key)
        .on_conflict_do_nothing(index_elements=[JobRun.job, JobRun.key])
        .returning(JobRun.job)
    )
    return (await session.execute(stmt)).scalar_one_or_none() is not None
