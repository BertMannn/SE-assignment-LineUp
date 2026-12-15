from datetime import UTC
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from pydantic import AwareDatetime, BaseModel

from app.authentication.service import Account
from app.data_access.notifications import NotificationType

from .authentication import Success, require_player
from .errors import unavailable


class NotificationResponse(BaseModel):
    id: UUID
    type: NotificationType
    activity_id: UUID
    created_at: AwareDatetime


def notifications(
    request: Request, account: Annotated[Account, Depends(require_player)],
) -> Success[list[NotificationResponse]]:
    service = request.app.state.notifications
    if service is None:
        raise unavailable()
    return Success[list[NotificationResponse]](data=[
        NotificationResponse(
            id=row.id, type=row.type, activity_id=row.activity_id, created_at=row.created_at.astimezone(UTC),
        )
        for row in service.list(account.id)
    ])
