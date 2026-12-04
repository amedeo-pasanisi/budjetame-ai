"""Contact link endpoints (issue #155, ADR-0040): a Contact Wallet's
invitation (create, revoke) and its link (cut) under `/wallets/{id}`, and
the invitation as the Account that opens it meets it under `/invitations`
(preview, accept).

The Wallet-side endpoints are authorised by ownership like every Wallet
write: 403 for a foreign or missing Wallet (ADR-0003), so an Account on
neither side of a link cannot touch it. The invitation endpoints are
authorised by the token — the one door between two Accounts — and still
need a signed-in Account: the link sends a visitor through sign in or
register first. A used, revoked or unknown token is 403. No response
carries another Account's email or id: the opener reads the name the
inviter typed, and each side its own Wallet. A broken rule answers 422 with
its `code` (`app/rule_errors.py`), a taken Wallet name 409.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_account
from app.change_signal import ChangeSignal
from app.deps import get_session
from app.models import Account
from app.rule_errors import rule_violation
from app.schemas import (
    ContactInvitationAccept,
    ContactInvitationCreate,
    ContactInvitationPreview,
    WalletOut,
)
from app.services import contact_links as contact_link_service
from app.services import scoping
from app.wallets import owned_wallet_or_403, wallet_out

router = APIRouter(prefix="/wallets", tags=["contact links"])
invitations_router = APIRouter(prefix="/invitations", tags=["contact links"])

_WALLET_NAME_TAKEN = "A Wallet with this name already exists"


def _invitation_not_found() -> HTTPException:
    return HTTPException(status_code=403, detail="Invitation not found")


@router.post("/{wallet_id}/invitation", response_model=WalletOut, status_code=201)
def create_invitation(
    wallet_id: int,
    payload: ContactInvitationCreate,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> WalletOut:
    """Create the Contact Wallet's invitation under the name the inviter
    goes by. Only an active Contact Wallet with no link can invite; a
    pending invitation is replaced. Answers the Wallet, with the token the
    link is built from."""
    wallet = owned_wallet_or_403(session, account, wallet_id)
    try:
        contact_link_service.create_invitation(session, wallet, payload.name)
    except contact_link_service.ContactLinkRuleError as error:
        raise rule_violation(error) from None
    return wallet_out(session, wallet)


@router.delete("/{wallet_id}/invitation", response_model=WalletOut)
def revoke_invitation(
    wallet_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> WalletOut:
    """Revoke the Wallet's pending invitation: its link stops working.
    Idempotent."""
    wallet = owned_wallet_or_403(session, account, wallet_id)
    contact_link_service.revoke_invitation(session, wallet)
    return wallet_out(session, wallet)


@router.delete("/{wallet_id}/link", response_model=WalletOut)
def cut_link(
    wallet_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> WalletOut:
    """Cut the Contact link of one's own Contact Wallet, from either side.
    Both Accounts keep their Wallets and Transactions. Idempotent: a Wallet
    with no link is answered as it is. The other side's open app is told
    (issue #159): its Wallet no longer reads as linked."""
    wallet = owned_wallet_or_403(session, account, wallet_id)
    signal.counterpart(contact_link_service.cut_link(session, wallet))
    return wallet_out(session, wallet)


@invitations_router.get("/{token}", response_model=ContactInvitationPreview)
def read_invitation(
    token: str,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> ContactInvitationPreview:
    """What the join step shows before accepting: the inviter's typed name,
    nothing else. One's own invitation, and one from an Account already
    linked to the caller, are refused here already (422), so the step can
    say why instead of offering a choice that cannot be saved."""
    try:
        invitation = contact_link_service.invitation_for(session, account.id, token)
    except contact_link_service.InvitationNotFound:
        raise _invitation_not_found() from None
    except contact_link_service.ContactLinkRuleError as error:
        raise rule_violation(error) from None
    return ContactInvitationPreview(inviter_name=invitation.inviter_name)


@invitations_router.post("/{token}/accept", response_model=WalletOut)
def accept_invitation(
    token: str,
    payload: ContactInvitationAccept,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> WalletOut:
    """Open the invitation: tie the inviter's Contact Wallet to the one the
    caller picks (`wallet_id`) or to a new one it names (`name`). A typed
    name any Wallet of the caller already has is a 409 — nothing is matched
    by name (CONTEXT.md). The invitation is spent only by a success.
    Answers the caller's Wallet, now linked; the inviter's open app is told
    (issue #159): its Wallet turns linked and its invitation is gone."""
    try:
        wallet = contact_link_service.accept_invitation(
            session,
            account.id,
            token,
            wallet_id=payload.wallet_id,
            name=payload.name,
        )
    except contact_link_service.InvitationNotFound:
        raise _invitation_not_found() from None
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail="Wallet not found") from None
    except contact_link_service.ContactLinkRuleError as error:
        session.rollback()
        raise rule_violation(error) from None
    except contact_link_service.WalletNameTaken:
        session.rollback()
        raise HTTPException(status_code=409, detail=_WALLET_NAME_TAKEN) from None
    except IntegrityError as cause:
        # A race the pre-checks lost: the name went to another Wallet, or
        # one of the two Wallets or Accounts was linked in the same instant.
        session.rollback()
        if "uq_wallets_account_name_lower" in str(cause.orig):
            raise HTTPException(status_code=409, detail=_WALLET_NAME_TAKEN) from cause
        raise HTTPException(
            status_code=422, detail="This Contact link can no longer be made"
        ) from cause
    signal.counterpart(contact_link_service.counterpart(session, wallet))
    return wallet_out(session, wallet)
