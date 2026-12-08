from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from app.venue.service import VenueSelection

from .authentication import Success, verified_token_subject


def me_venue(
    request: Request, account_id: Annotated[UUID, Depends(verified_token_subject)],
) -> Success[VenueSelection]:
    selection = request.app.state.venue_access.select_venue(account_id)
    return Success[VenueSelection](data=selection)
