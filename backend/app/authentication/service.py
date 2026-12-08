from dataclasses import dataclass
from secrets import token_urlsafe
from typing import Literal, cast
from uuid import UUID, uuid4

from email_validator import EmailNotValidError, validate_email
from sqlalchemy.orm import Session, sessionmaker

from app.data_access.accounts import find_account_for_login, find_current_account, insert_player
from app.data_access.models import User, normalize_email

from .passwords import MAX_PASSWORD_LENGTH, InvalidPassword, hash_password, verify_password
from .tokens import ACCESS_TOKEN_SECONDS, AccessTokens, InvalidToken


class InvalidEmail(ValueError):
    """The address cannot be accepted for registration."""


class EmailAlreadyRegistered(ValueError):
    """The canonical address belongs to an existing account."""


class InvalidCredentials(ValueError):
    """The presented credentials could not authenticate an account."""


@dataclass(frozen=True)
class Account:
    id: UUID
    email: str
    role: Literal["player", "venue_manager"]
    authorized_venue_id: UUID | None

    @classmethod
    def from_user(cls, user: User) -> "Account":
        role = cast(Literal["player", "venue_manager"], user.role)
        return cls(user.id, user.email, role, user.authorized_venue_id)


@dataclass(frozen=True, repr=False)
class LoginSession:
    access_token: str
    account: Account
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int = ACCESS_TOKEN_SECONDS


def _can_normalize(email: str) -> bool:
    try:
        email.encode("utf-8")
    except UnicodeError:
        return False
    return "\x00" not in email


def _validate_email_syntax(email: str) -> None:
    try:
        # Use the validator only for syntax. PostgreSQL determines the account identity.
        validate_email(email, check_deliverability=False, test_environment=True)
    except EmailNotValidError:
        pass
    else:
        return
    raise InvalidEmail("Enter a valid email address")


class Authentication:
    def __init__(self, sessions: sessionmaker[Session], tokens: AccessTokens) -> None:
        self._sessions = sessions
        self._tokens = tokens
        self._dummy_hash = hash_password(token_urlsafe(32))

    def register(self, email: str, password: str) -> Account:
        if not _can_normalize(email):
            raise InvalidEmail("Enter a valid email address")
        with self._sessions.begin() as session:
            canonical_email = normalize_email(session, email)
            _validate_email_syntax(canonical_email)
            user = insert_player(
                session, account_id=uuid4(), email=canonical_email,
                password_hash=hash_password(password),
            )
            if user is None:
                raise EmailAlreadyRegistered
            return Account.from_user(user)

    def login(self, email: str, password: str) -> LoginSession:
        if not 1 <= len(password) <= MAX_PASSWORD_LENGTH:
            raise InvalidPassword("Enter a password of 1–128 characters")
        user_hash = None
        account = None
        if _can_normalize(email):
            with self._sessions() as session:
                user = find_account_for_login(session, normalize_email(session, email))
                if user is not None:
                    user_hash = user.password_hash
                    account = Account.from_user(user)
        if not verify_password(password, user_hash, dummy_hash=self._dummy_hash) or account is None:
            raise InvalidCredentials
        return LoginSession(self._tokens.issue(account.id), account)

    def verify_access_token(self, token: str) -> UUID:
        return self._tokens.verify(token)

    def resolve_current_account(self, account_id: UUID) -> Account:
        with self._sessions() as session:
            user = find_current_account(session, account_id)
            if user is None:
                raise InvalidToken("Invalid access token")
            return Account.from_user(user)
