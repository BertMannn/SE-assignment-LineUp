from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.data_access.notifications import NotificationRecord, read_notifications


class Notifications:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def list(self, player_id: UUID) -> list[NotificationRecord]:
        with self._sessions() as session:
            return read_notifications(session, player_id)
