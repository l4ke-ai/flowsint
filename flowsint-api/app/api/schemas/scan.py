from datetime import datetime, timezone
from typing import Annotated, Any, List, Optional

from pydantic import UUID4, AfterValidator, BaseModel

from .base import ORMBase


def _as_utc(value: datetime) -> datetime:
    # The database keeps UTC without the zone, and a browser would read it as local
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]


class ScanCreate(BaseModel):
    values: Optional[List[str]] = None
    sketch_id: Optional[UUID4] = None
    status: Optional[str] = None
    details: Optional[Any] = None


class ScanRead(ORMBase):
    id: UUID4
    sketch_id: Optional[UUID4]
    name: Optional[str] = None
    status: Optional[str]
    started_at: Optional[UtcDatetime] = None
    completed_at: Optional[UtcDatetime] = None
    error: Optional[str] = None
