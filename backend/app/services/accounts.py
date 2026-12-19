"""What an Account's email proves about who holds it (ADR-0021, amended).

Registration takes an email on trust (ADR-0020): until its owner has shown
up — through Google, or through the link of a reset email — the Account may
have been made by anyone, with a password of their own.
"""

from sqlalchemy.orm import Session

from app.models import Account
from app.security import end_sessions
from app.services import contact_links as contact_link_service


def hand_over_to_owner(session: Session, account: Account) -> set[int]:
    """The owner of the email has arrived through Google at an Account
    whose email nobody had proven: make it theirs alone. Everything that
    would keep whoever registered it in, or keep telling them what the
    owner does, goes:

    - the password, and every session opened with it;
    - the Contact links and the invitations still out — a link would go on
      mirroring the owner's Transactions to the other side;
    - the Assistant Settings — a key of theirs would receive what the owner
      says to the Assistant.

    What was entered in the ledger stays, for the owner to see and remove.
    Returns the Accounts that were linked, to signal after the caller's
    commit. The owner sets a password again with a reset email."""
    account.password_hash = None
    account.email_proven = True
    end_sessions(account)
    account.assistant_provider = None
    account.assistant_model = None
    account.assistant_key_encrypted = None
    return contact_link_service.cut_all(session, account.id)


def prove_by_reset(account: Account) -> None:
    """A password was just set from the link of a reset email: the email
    is proven and the password is its owner's. Whoever was signed in with
    the old one is signed out."""
    account.email_proven = True
    end_sessions(account)
