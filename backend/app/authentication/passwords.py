from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError


MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128

_hasher = PasswordHasher(
    type=Type.ID, memory_cost=19_456, time_cost=2, parallelism=1, salt_len=16, hash_len=32
)


class InvalidPassword(ValueError):
    """A new password does not meet the provisioning policy."""


def validate_new_password(password: str) -> None:
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise InvalidPassword("A new password must be 15–128 characters")
    try:
        password.encode("utf-8")
    except UnicodeError:
        pass
    else:
        return
    raise InvalidPassword("A new password must be valid Unicode")


def hash_password(password: str) -> str:
    validate_new_password(password)
    return _hasher.hash(password)


def verify_password(password: str, stored_hash: str | None, *, dummy_hash: str | None = None) -> bool:
    # Login can verify any nonempty candidate within the input bound.
    if not 1 <= len(password) <= MAX_PASSWORD_LENGTH:
        return False
    if stored_hash is not None and stored_hash.startswith("$argon2id$"):
        try:
            # Only pass LineUp's configured profile to Argon2. A damaged record can
            # otherwise select its own memory and iteration costs.
            if not _hasher.check_needs_rehash(stored_hash):
                return _hasher.verify(stored_hash, password)
        except (VerifyMismatchError, UnicodeError):
            return False
        except (InvalidHashError, VerificationError):
            pass
    if dummy_hash is not None:
        # A match against the dummy hash can never authenticate a caller.
        verify_password(password, dummy_hash)
    return False
