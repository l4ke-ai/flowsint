from typing import Any, List

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.schemas.profile import ProfileCreate, ProfileRead, ProfileUpdate
from flowsint_core.core.login_limit import LoginAttempt, TooManyAttempts
from flowsint_core.core.models import Profile
from flowsint_core.core.postgre_db import get_db
from flowsint_core.core.services import (
    AuthenticationError,
    ConflictError,
    DatabaseError,
    create_auth_service,
)

router = APIRouter()


@router.post("/token")
def login_for_access_token(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
) -> Any:
    attempt = LoginAttempt(form_data.username, _address(request))
    try:
        attempt.begin()
        answer = create_auth_service(db).authenticate(
            form_data.username, form_data.password
        )
        attempt.succeed()
        return answer
    except TooManyAttempts as e:
        raise HTTPException(
            status_code=429,
            detail=str(e),
            headers={"Retry-After": str(e.retry_after_s)},
        )
    except AuthenticationError:
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    except (DatabaseError, SQLAlchemyError) as e:
        print(f"[ERROR] DB error during login: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


def _address(request: Request) -> str | None:
    # nginx sets the header itself, and only the host can reach the API without it
    return request.headers.get("x-real-ip") or (
        request.client.host if request.client else None
    )


@router.post("/sign-out-everywhere", status_code=status.HTTP_204_NO_CONTENT)
def sign_out_everywhere(
    db: Session = Depends(get_db), current_user: Profile = Depends(get_current_user)
) -> None:
    """Revoke all the tokens of the user, this one as well."""
    create_auth_service(db).revoke_tokens(current_user)


@router.post("/register", status_code=201)
def register(user: ProfileCreate, db: Session = Depends(get_db)) -> Any:
    service = create_auth_service(db)
    try:
        return service.register(user.email, user.password)
    except ConflictError:
        raise HTTPException(status_code=400, detail="Email already registered")
    except (DatabaseError, SQLAlchemyError) as e:
        print(f"[ERROR] DB error during registration: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.get("/me", response_model=ProfileRead)
def get_me(current_user: Profile = Depends(get_current_user)) -> Any:
    return current_user


@router.put("/me", response_model=ProfileRead)
def update_me(
    payload: ProfileUpdate,
    db: Session = Depends(get_db),
    current_user: Profile = Depends(get_current_user),
) -> Any:
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(current_user, key, value)
    db.commit()
    db.refresh(current_user)
    return current_user


@router.get("/users/search", response_model=List[ProfileRead])
def search_users(
    q: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    current_user: Profile = Depends(get_current_user),
) -> Any:
    """Search users by email prefix for the share dialog autocomplete."""
    results = (
        db.query(Profile)
        .filter(
            Profile.email.ilike(f"{q}%"),
            Profile.id != current_user.id,
        )
        .limit(5)
        .all()
    )
    return results
