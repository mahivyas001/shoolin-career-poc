from dataclasses import dataclass
from typing import Literal

from fastapi import Header, HTTPException, status

UserRole = Literal["candidate", "recruiter_admin", "admin"]
VALID_ROLES: set[str] = {"candidate", "recruiter_admin", "admin"}


@dataclass(frozen=True)
class CurrentUser:
    user_id: str
    role: UserRole


def get_current_user(
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
) -> CurrentUser:
    if not x_user_id or not x_user_id.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-User-Id header.",
        )
    if not x_user_role or x_user_role not in VALID_ROLES:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or missing X-User-Role header. Expected one of: {sorted(VALID_ROLES)}",
        )
    return CurrentUser(user_id=x_user_id.strip(), role=x_user_role)  # type: ignore[arg-type]
