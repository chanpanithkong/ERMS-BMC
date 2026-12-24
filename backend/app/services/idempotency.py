"""SRS 17.1: `Idempotency-Key`. The key is saved in the same transaction as the work, so both exist or neither does."""
import hashlib
import uuid
from datetime import timedelta
from typing import Any, Dict, Optional
from fastapi import Depends, Request
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user
from app.core.exceptions import bad_request, conflict
from app.models.base import utc_now
from app.models.finance import IdempotencyKey

KEEP = timedelta(days=7)


class Once:
    """Usage: `if (again := await once.start()): return again` … work … `return await once.finish(ok(...))`"""

    def __init__(self, db: AsyncSession, user_id: uuid.UUID, key: str, endpoint: str, request_hash: str):
        self.db, self.user_id, self.key, self.endpoint, self.hash = db, user_id, key, endpoint, request_hash
        self.row: Optional[IdempotencyKey] = None

    async def start(self) -> Optional[Dict[str, Any]]:
        row = IdempotencyKey(user_id=self.user_id, key=self.key, endpoint=self.endpoint, request_hash=self.hash, created_at=utc_now())
        try:
            async with self.db.begin_nested():  # a second request with the key waits here for the first one
                self.db.add(row)
            self.row = row
            return None
        except IntegrityError:
            pass
        found = (await self.db.execute(select(IdempotencyKey).where(IdempotencyKey.user_id == self.user_id, IdempotencyKey.key == self.key))).scalar_one()
        if found.request_hash != self.hash or found.endpoint != self.endpoint:
            raise conflict("IDEMPOTENCY_KEY_REUSED", "This request key was already used for something else. Reload the page and try again.", "សូមផ្ទុកទំព័រឡើងវិញ រួចព្យាយាមម្តងទៀត")
        if found.response is None:
            raise conflict("REQUEST_IN_PROGRESS", "The same request is still being processed", "សំណើដដែលកំពុងដំណើរការ")
        return found.response

    async def finish(self, response: Dict[str, Any]) -> Dict[str, Any]:
        """Stores the answer and commits."""
        if self.row is not None:
            self.row.response = response
        await self.db.commit()
        return response


async def once(request: Request, cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> Once:
    key = (request.headers.get("Idempotency-Key") or "").strip()
    if not 8 <= len(key) <= 80:
        raise bad_request("IDEMPOTENCY_KEY_REQUIRED", "Send an Idempotency-Key header with this request")
    return Once(db, cu.id, key, f"{request.method} {request.url.path}"[:200], hashlib.sha256(await request.body()).hexdigest())


async def forget_old_keys(db: AsyncSession) -> None:
    await db.execute(delete(IdempotencyKey).where(IdempotencyKey.created_at < utc_now() - KEEP))
