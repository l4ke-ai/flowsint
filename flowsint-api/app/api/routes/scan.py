from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.schemas.scan import ScanRead
from flowsint_core.core.models import Profile, Scan
from flowsint_core.core.postgre_db import get_db
from flowsint_core.core.services import (
    NotFoundError,
    PermissionDeniedError,
    create_scan_service,
)

router = APIRouter()


@router.get("/sketch/{id}", response_model=List[ScanRead])
def get_scans(
    id: UUID,
    db: Session = Depends(get_db),
    current_user: Profile = Depends(get_current_user),
) -> List[Scan]:
    """Get all scans accessible to the current user, linked to a sketch."""
    service = create_scan_service(db)
    scans: List[Scan] = service.get_accessible_scans_by_sketch_id(current_user.id, id)
    return scans


@router.get("/{id}", response_model=ScanRead)
def get_scan_by_id(
    id: UUID,
    db: Session = Depends(get_db),
    current_user: Profile = Depends(get_current_user),
) -> Scan:
    service = create_scan_service(db)
    try:
        return service.get_by_id(id, current_user.id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Scan not found")
    except PermissionDeniedError:
        raise HTTPException(status_code=403, detail="Forbidden")


@router.post("/{id}/stop", response_model=ScanRead)
def stop_scan(
    id: UUID,
    db: Session = Depends(get_db),
    current_user: Profile = Depends(get_current_user),
) -> Scan:
    """Stop a running scan. What it has already found stays in the graph."""
    service = create_scan_service(db)
    try:
        return service.stop(id, current_user.id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Scan not found")
    except PermissionDeniedError:
        raise HTTPException(status_code=403, detail="Forbidden")


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_scan_by_id(
    id: UUID,
    db: Session = Depends(get_db),
    current_user: Profile = Depends(get_current_user),
) -> None:
    service = create_scan_service(db)
    try:
        service.delete(id, current_user.id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Scan not found")
    except PermissionDeniedError:
        raise HTTPException(status_code=403, detail="Forbidden")
