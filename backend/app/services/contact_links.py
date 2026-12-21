"""Contact link rules (issue #155, ADR-0040). Called by the HTTP layer;
never from tests.

A Contact link ties one Contact Wallet of one Account to one Contact Wallet
of another, each standing for the other person. It is made through an
invitation created from a Contact Wallet, on which the inviter types the
name they go by; the Account that opens it picks one of its Contact Wallets
or types a name, which creates one — an existing Wallet is never matched by
name (CONTEXT.md). An invitation works once and can be revoked; a Contact
Wallet carries at most one link, two Accounts at most one between them, and
either side can cut it, keeping its Wallets and Transactions.

Every other end of a link is a cascade of the foreign keys, not code here
(issue #160): deleting a linked Contact Wallet (it has no Transaction, so
the delete cuts the link rather than being refused), deleting the Account,
and a Restore, which replaces every Wallet. Each takes the pending mirrored
Drafts between the two Accounts with the link, in both directions.

The link is the only row two Accounts share, and the name the inviter typed
is the only thing of one Account the other reads here: no id, no email.
What a link *does* — mirroring — is not in this module.
"""

import secrets
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import ColumnElement, delete, or_, select
from sqlalchemy.orm import Session

from app.models import ContactInvitation, ContactLink, Wallet, WalletType
from app.services import scoping
from app.services.rules import RuleError


class InvitationNotFound(Exception):
    """No pending invitation has this token: it never existed, was opened
    already, or was revoked. The three are indistinguishable (ADR-0003)."""


class ContactLinkRuleError(RuleError):
    """A Contact link rule refused the write; it names itself by `code`."""


class WalletNameTaken(Exception):
    """The name typed for the new Contact Wallet is already a Wallet of the
    Account, of any type, active or frozen. It is refused, never linked."""


@dataclass(frozen=True)
class Counterpart:
    """The other side of a Wallet's Contact link, for the code that acts on
    it (mirroring, the live signal): the other Account, the Contact Wallet
    it holds in return, and the name the other person is shown under on
    *this* side, and the link itself, which is what mirrored Drafts and
    pairs hang on (issue #156). The ids never leave the server."""

    account_id: int
    wallet_id: int
    name: str
    link_id: int


@dataclass(frozen=True)
class WalletLinkState:
    """What a Wallet's read model says about Contact links: whether it is
    linked and under which name the other person is shown, or the pending
    invitation it has out. Never both."""

    linked_name: str | None = None
    invitation: ContactInvitation | None = None

    @property
    def linked(self) -> bool:
        return self.linked_name is not None


def _own_invitation() -> ContactLinkRuleError:
    return ContactLinkRuleError("This is your own invitation", code="invitation.own")


def _already_linked() -> ContactLinkRuleError:
    return ContactLinkRuleError(
        "You already have a Contact link with this person",
        code="invitation.already_linked",
    )


# --- The two sides of a link --------------------------------------------------
# A link stores its inviter's and its invitee's Account and Wallet in two
# pairs of columns. Which pair a Wallet or an Account is on is decided here
# and nowhere else.


@dataclass(frozen=True)
class _Side:
    """One side of a link: an Account and the Contact Wallet it holds for
    the other person."""

    account_id: int
    wallet_id: int
    is_inviter: bool


def _sides(link: ContactLink) -> tuple[_Side, _Side]:
    """The inviter's side, then the invitee's."""
    return (
        _Side(link.inviter_account_id, link.inviter_wallet_id, is_inviter=True),
        _Side(link.invitee_account_id, link.invitee_wallet_id, is_inviter=False),
    )


def _mine_and_theirs(
    link: ContactLink, *, wallet_id: int | None = None, account_id: int | None = None
) -> tuple[_Side, _Side] | None:
    """The side holding the Wallet (or the Account), then the other side;
    None when neither side is it."""
    inviter, invitee = _sides(link)
    for mine, theirs in ((inviter, invitee), (invitee, inviter)):
        if mine.wallet_id == wallet_id or mine.account_id == account_id:
            return mine, theirs
    return None


def _on_wallets(wallet_ids: Iterable[int]) -> ColumnElement[bool]:
    """The links one of the Wallets is on, whichever side."""
    ids = list(wallet_ids)
    return or_(
        ContactLink.inviter_wallet_id.in_(ids), ContactLink.invitee_wallet_id.in_(ids)
    )


def _of_account(account_id: int) -> ColumnElement[bool]:
    """The links the Account is on, whichever side."""
    return or_(
        ContactLink.inviter_account_id == account_id,
        ContactLink.invitee_account_id == account_id,
    )


def _link_of(session: Session, wallet_id: int) -> ContactLink | None:
    """The link the Wallet is on, whichever side it is."""
    return session.scalar(select(ContactLink).where(_on_wallets([wallet_id])))


def _shown_name(link: ContactLink, wallet: Wallet) -> str:
    """The other person's name as the Wallet's owner reads it: the name the
    inviter typed, for the Account that opened the invitation; for the
    inviter nothing crossed back (ADR-0040), so it is the name of its own
    Contact Wallet, which stands for that person."""
    sides = _mine_and_theirs(link, wallet_id=wallet.id)
    assert sides is not None  # the caller found the link by this Wallet
    return wallet.name if sides[0].is_inviter else link.inviter_name


def counterpart(session: Session, wallet: Wallet) -> Counterpart | None:
    """The other side of the Wallet's Contact link, or None when it carries
    none."""
    link = _link_of(session, wallet.id)
    if link is None:
        return None
    sides = _mine_and_theirs(link, wallet_id=wallet.id)
    assert sides is not None
    theirs = sides[1]
    return Counterpart(
        account_id=theirs.account_id,
        wallet_id=theirs.wallet_id,
        name=_shown_name(link, wallet),
        link_id=link.id,
    )


def wallet_on(session: Session, link_id: int | None, account_id: int) -> Wallet | None:
    """The Contact Wallet an Account holds on a link — the one that stands
    for the other person — or None when the link is gone or not its own."""
    link = session.get(ContactLink, link_id) if link_id is not None else None
    sides = _mine_and_theirs(link, account_id=account_id) if link is not None else None
    return session.get(Wallet, sides[0].wallet_id) if sides is not None else None


def linked_accounts(session: Session, account_id: int) -> set[int]:
    """Every Account on the other side of one of this Account's Contact
    links. Read before a write that cuts them all by cascade — deleting the
    Account, a Restore (issue #160) — to signal them after the commit."""
    links = session.scalars(select(ContactLink).where(_of_account(account_id))).all()
    others = (_mine_and_theirs(link, account_id=account_id) for link in links)
    return {sides[1].account_id for sides in others if sides is not None}


def cut_all(session: Session, account_id: int) -> set[int]:
    """Cut every Contact link of the Account and withdraw every invitation
    it has out; the pending mirrored Drafts between it and each other side
    go with the link. Both sides keep their Wallets and Transactions.
    Returns the Accounts that were on the other side, to signal after the
    caller's commit."""
    others = linked_accounts(session, account_id)
    session.execute(delete(ContactLink).where(_of_account(account_id)))
    session.execute(
        delete(ContactInvitation).where(ContactInvitation.account_id == account_id)
    )
    return others


def link_states(session: Session, wallets: list[Wallet]) -> dict[int, WalletLinkState]:
    """The link state of each of the given Wallets, by Wallet id. A Wallet
    with neither a link nor an invitation is absent: `WalletLinkState()`."""
    by_id = {wallet.id: wallet for wallet in wallets}
    if not by_id:
        return {}
    states: dict[int, WalletLinkState] = {}
    links = session.scalars(select(ContactLink).where(_on_wallets(by_id))).all()
    for link in links:
        for side in _sides(link):
            if side.wallet_id in by_id:
                states[side.wallet_id] = WalletLinkState(
                    linked_name=_shown_name(link, by_id[side.wallet_id])
                )
    invitations = session.scalars(
        select(ContactInvitation).where(ContactInvitation.wallet_id.in_(by_id))
    ).all()
    for invitation in invitations:
        states.setdefault(invitation.wallet_id, WalletLinkState(invitation=invitation))
    return states


def _check_linkable(session: Session, wallet: Wallet) -> None:
    """Only an active Contact Wallet that carries no link can be invited
    from or picked."""
    if wallet.type != WalletType.CONTACT.value:
        raise ContactLinkRuleError(
            "Only a Contact Wallet can carry a Contact link",
            code="contact_link.not_contact",
        )
    if wallet.frozen:
        raise ContactLinkRuleError(
            "A frozen Wallet cannot be linked", code="contact_link.wallet_frozen"
        )
    if _link_of(session, wallet.id) is not None:
        raise ContactLinkRuleError(
            "This Contact Wallet already carries a Contact link",
            code="contact_link.wallet_linked",
        )


def _drop_invitation(session: Session, wallet_id: int) -> None:
    session.execute(
        delete(ContactInvitation).where(ContactInvitation.wallet_id == wallet_id)
    )


def create_invitation(session: Session, wallet: Wallet, name: str) -> ContactInvitation:
    """The Wallet's invitation, under the name the inviter goes by. A
    pending one is replaced: its link stops working."""
    _check_linkable(session, wallet)
    _drop_invitation(session, wallet.id)
    invitation = ContactInvitation(
        account_id=wallet.account_id,
        wallet_id=wallet.id,
        inviter_name=name,
        token=secrets.token_urlsafe(24),
    )
    session.add(invitation)
    session.commit()
    return invitation


def revoke_invitation(session: Session, wallet: Wallet) -> None:
    """Revoke the Wallet's pending invitation; with none out, nothing
    happens."""
    _drop_invitation(session, wallet.id)
    session.commit()


def _accounts_linked(session: Session, account_id: int, other_account_id: int) -> bool:
    # A link is between two different Accounts (a CHECK), so one that both
    # are on is the one between them.
    return (
        session.scalar(
            select(ContactLink.id).where(
                _of_account(account_id), _of_account(other_account_id)
            )
        )
        is not None
    )


def invitation_for(
    session: Session, account_id: int, token: str, *, lock: bool = False
) -> ContactInvitation:
    """The pending invitation behind the token, as the Account opening it
    may use it: `InvitationNotFound` for a used, revoked or unknown one, a
    rule error for one's own and for one from an Account already linked to
    the opener."""
    stmt = select(ContactInvitation).where(ContactInvitation.token == token)
    if lock:
        stmt = stmt.with_for_update()
    invitation = session.scalar(stmt)
    if invitation is None:
        raise InvitationNotFound()
    if invitation.account_id == account_id:
        raise _own_invitation()
    if _accounts_linked(session, account_id, invitation.account_id):
        raise _already_linked()
    return invitation


def accept_invitation(
    session: Session,
    account_id: int,
    token: str,
    *,
    wallet_id: int | None = None,
    name: str | None = None,
) -> Wallet:
    """Open the invitation: tie the inviter's Contact Wallet to the one the
    opener picked (`wallet_id`) or to a new one named `name`, and spend the
    invitation. One database transaction — a refusal writes nothing and
    leaves the invitation pending. A typed name that any Wallet of the
    opener already has is refused (`WalletNameTaken`), never matched; a
    foreign `wallet_id` is `scoping.NotOwned`. Returns the opener's Wallet."""
    # The row lock makes the invitation single-use under a race: the second
    # opener waits, then finds it gone.
    invitation = invitation_for(session, account_id, token, lock=True)
    if wallet_id is not None:
        wallet = session.scalar(
            select(Wallet)
            .where(Wallet.id == wallet_id, Wallet.account_id == account_id)
            .with_for_update()
        )
        if wallet is None:
            raise scoping.NotOwned()
        _check_linkable(session, wallet)
        # Linked, the Wallet can no longer be invited from.
        _drop_invitation(session, wallet.id)
    else:
        assert name is not None
        if scoping.name_is_taken(session, Wallet, account_id, name):
            raise WalletNameTaken(name)
        # A Contact Wallet starts at €0: no Opening Balance to seed.
        wallet = Wallet(account_id=account_id, name=name, type=WalletType.CONTACT.value)
        session.add(wallet)
        session.flush()
    session.add(
        ContactLink(
            inviter_account_id=invitation.account_id,
            inviter_wallet_id=invitation.wallet_id,
            invitee_account_id=account_id,
            invitee_wallet_id=wallet.id,
            inviter_name=invitation.inviter_name,
        )
    )
    session.delete(invitation)
    session.commit()
    session.refresh(wallet)
    return wallet


def cut_link(session: Session, wallet: Wallet) -> Counterpart | None:
    """Cut the Wallet's Contact link, from either side. Both Accounts keep
    their Contact Wallets and Transactions. Returns who was on the other
    side — None when the Wallet carried no link, and nothing happens."""
    other = counterpart(session, wallet)
    if other is None:
        return None
    session.execute(delete(ContactLink).where(_on_wallets([wallet.id])))
    session.commit()
    return other
