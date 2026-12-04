"""Group and Member business rules (issue #139). Called by the HTTP layer;
never from tests.

A Group is the one exception to Account isolation (ADR-0037): its rows carry
no `account_id`, and `claimed_group_or_raise` is the authorisation rule that
replaces `scoping.owned_or_raise` for them — a Group exists for an Account
only while that Account claims one of its Members. Every read and write of
Group data goes through it.

For each Account in a Group, every other Member is one of that Account's
Contact Wallets (ADR-0038); the Member link says which. A name that matches
an existing Contact Wallet is never linked or renamed without the Account
saying so.

An Account enters a Group through its one invitation token (issue #140):
`invited_group_or_raise` is the only way to a Group one claims nothing in,
and `join_group` the only write behind it. Joining, and opening the Group
afterwards, give the Account a Contact Wallet for each other Member whose
name is free; the others stay unresolved until `resolve_member_link`.

A Restore replaces the Account's Wallets and nothing of a Group (issue
#150): `relink_after_restore` re-attaches its links by name and leaves a
link with no Wallet where no name matches — unresolved too, but never
given a Wallet silently.
"""

import secrets
from dataclasses import dataclass

from sqlalchemy import Select, delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.models import (
    DraftOrigin,
    DraftTransaction,
    Group,
    GroupMember,
    MemberLink,
    Share,
    SharedExpense,
    TransactionType,
    Wallet,
    WalletType,
)
from app.services import scoping
from app.services.rules import RuleError


class NotInGroup(Exception):
    """The Account claims no Member of the Group, or the Group (or the
    Member asked for) does not exist: the two are indistinguishable, like
    foreign and missing rows under ADR-0003."""


class MemberNameTaken(Exception):
    """A Member with this name (case-insensitive) already exists in the Group."""


class ContactWalletExists(Exception):
    """The typed name is one of the Account's Contact Wallets: it must be
    picked, never linked silently (ADR-0038)."""


class WalletNameTaken(Exception):
    """The typed name is held by a Wallet of the Account that cannot stand
    for a Member — another type, or a frozen Contact Wallet — so no Contact
    Wallet can be created under it."""


class GroupRuleError(RuleError):
    """A Group rule was broken; the message says which."""


@dataclass(frozen=True)
class MemberView:
    """A Member as one Account sees it: the shared row plus that Account's
    own Contact Wallet for it, if it has said which. `match_wallet_id` is
    the question still open for an unresolved Member: the Account's Contact
    Wallet with the Member's name that may or may not be the same person."""

    member: GroupMember
    wallet_id: int | None
    match_wallet_id: int | None = None


def claimed_group_or_raise(session: Session, account_id: int, group_id: int) -> Group:
    """The Group, if the Account claims one of its Members; `NotInGroup`
    otherwise — including when the Group does not exist (ADR-0037)."""
    group = session.scalar(
        select(Group)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(Group.id == group_id, GroupMember.account_id == account_id)
    )
    if group is None:
        raise NotInGroup()
    return group


def groups_of(account_id: int) -> Select[tuple[int]]:
    """The ids of the Groups an Account currently claims a Member in, as a
    subquery: the one definition of "the Groups it is in"."""
    return select(GroupMember.group_id).where(GroupMember.account_id == account_id)


def members_in_order(session: Session, group: Group) -> list[GroupMember]:
    """The Group's Members in Member order — the order every list shows
    them in and the leftover cents of an equal split follow."""
    return list(
        session.scalars(
            select(GroupMember)
            .where(GroupMember.group_id == group.id)
            .order_by(GroupMember.position)
        )
    )


def list_groups(session: Session, account_id: int) -> list[tuple[Group, int]]:
    """The Groups the Account has a claim in, oldest first, each with its
    Member count."""
    rows = session.execute(
        select(Group, func.count(GroupMember.id))
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(Group.id.in_(groups_of(account_id)))
        .group_by(Group.id)
        .order_by(Group.id)
    ).all()
    return [(group, int(count)) for group, count in rows]


def _new_invitation_token() -> str:
    """An unguessable token for a Group's invitation link (ADR-0037)."""
    return secrets.token_urlsafe(24)


def invited_group_or_raise(session: Session, token: str) -> Group:
    """The Group a live invitation token leads to; `NotInGroup` for a
    revoked or unknown one — the holder learns nothing either way."""
    group = session.scalar(select(Group).where(Group.invitation_token == token))
    if group is None:
        raise NotInGroup()
    return group


def revoke_invitation(session: Session, group: Group) -> Group:
    """Replace the Group's invitation token: the old link stops working at
    once and the new one is the Group's only link (issue #140)."""
    group.invitation_token = _new_invitation_token()
    session.commit()
    return group


def unclaimed_members(session: Session, group: Group) -> list[GroupMember]:
    """The Members nobody claimed, in Member order: what a join may claim."""
    return list(
        session.scalars(
            select(GroupMember)
            .where(GroupMember.group_id == group.id, GroupMember.account_id.is_(None))
            .order_by(GroupMember.position)
        )
    )


def claims_member(session: Session, account_id: int, group: Group) -> bool:
    """Whether the Account already claims a Member of the Group."""
    return (
        session.scalar(
            select(GroupMember.id).where(
                GroupMember.group_id == group.id, GroupMember.account_id == account_id
            )
        )
        is not None
    )


def others_in_group(session: Session, group_id: int, account_id: int) -> list[int]:
    """The other Accounts that claim a Member of the Group: who sees what
    `account_id` writes in it, and so who the live signal tells (issue
    #148). Never leaves the server — no response carries an Account id."""
    return list(
        session.scalars(
            select(GroupMember.account_id).where(
                GroupMember.group_id == group_id,
                GroupMember.account_id.is_not(None),
                GroupMember.account_id != account_id,
            )
        )
    )


def group_id_of_shared_expense(session: Session, shared_expense_id: int) -> int | None:
    """The Group a Shared Expense belongs to, for the live signal (issue
    #148): a write on one Account's side of it is seen on the Group's page."""
    return session.scalar(
        select(SharedExpense.group_id).where(SharedExpense.id == shared_expense_id)
    )


def accounts_sharing_a_group(session: Session, account_id: int) -> set[int]:
    """Every other Account that claims a Member in any Group `account_id`
    is in — the one definition of "the two share a Group". It is who sees
    it when the Account's claims or sides all change at once (its
    deletion, a Restore: issue #148), and who its hand-recorded
    Transactions are mirrored to (issue #146)."""
    return set(
        session.scalars(
            select(GroupMember.account_id).where(
                GroupMember.group_id.in_(groups_of(account_id)),
                GroupMember.account_id.is_not(None),
                GroupMember.account_id != account_id,
            )
        )
    )


def create_group(
    session: Session, account_id: int, *, name: str, member_name: str
) -> Group:
    """Create a Group whose first Member is the creator, claimed by their
    Account — the claim is what makes the Group visible to them at all."""
    group = Group(name=name, invitation_token=_new_invitation_token())
    session.add(group)
    session.flush()
    session.add(
        GroupMember(
            group_id=group.id, name=member_name, position=0, account_id=account_id
        )
    )
    session.commit()
    session.refresh(group)
    return group


def rename_group(session: Session, group: Group, new_name: str) -> Group:
    """Rename the Group for everyone in it (issue #138). Group names are
    not unique — two Accounts may each be in a "Flat" — so there is no
    name to collide with."""
    group.name = new_name
    session.commit()
    return group


def members_for(session: Session, account_id: int, group: Group) -> list[MemberView]:
    """The Group's Members in Member order, each with the Account's own
    Contact Wallet for it — or, for an unresolved Member, the Contact
    Wallet of the same name the Account is asked about (ADR-0038). Only an
    active Contact Wallet that stands for no other Member of the Group can
    be "the same person"; any other Wallet holding the name offers no
    match, and the Account types another Wallet name."""
    rows = session.execute(
        select(GroupMember, MemberLink.wallet_id)
        .outerjoin(
            MemberLink,
            (MemberLink.member_id == GroupMember.id)
            & (MemberLink.account_id == account_id),
        )
        .where(GroupMember.group_id == group.id)
        .order_by(GroupMember.position)
    ).all()
    linked = {wallet_id for _, wallet_id in rows if wallet_id is not None}
    views: list[MemberView] = []
    for member, wallet_id in rows:
        match_wallet_id: int | None = None
        if wallet_id is None and member.account_id != account_id:
            namesake = scoping.named_row(session, Wallet, account_id, member.name)
            if (
                namesake is not None
                and namesake.type == WalletType.CONTACT.value
                and not namesake.frozen
                and namesake.id not in linked
            ):
                match_wallet_id = namesake.id
        views.append(
            MemberView(member=member, wallet_id=wallet_id, match_wallet_id=match_wallet_id)
        )
    return views


def _unlinked_members(
    session: Session, account_id: int, group: Group
) -> list[GroupMember]:
    """The other Members of the Group the Account has no Contact Wallet for
    yet, in Member order."""
    linked = select(MemberLink.member_id).where(MemberLink.account_id == account_id)
    return list(
        session.scalars(
            select(GroupMember)
            .where(
                GroupMember.group_id == group.id,
                GroupMember.account_id.is_distinct_from(account_id),
                GroupMember.id.not_in(linked),
            )
            .order_by(GroupMember.position)
        )
    )


def _link_unmatched_members(session: Session, account_id: int, group: Group) -> None:
    """Give the Account a Contact Wallet, named after them, for every other
    Member it has none for and whose name no Wallet of the Account holds
    (ADR-0038). A Member whose name is taken is left unresolved: the
    Account is asked, nothing is reused or renamed silently. The caller
    holds the Group lock and commits."""
    for member in _unlinked_members(session, account_id, group):
        if scoping.name_is_taken(session, Wallet, account_id, member.name):
            continue
        wallet = Wallet(
            account_id=account_id, name=member.name, type=WalletType.CONTACT.value
        )
        session.add(wallet)
        session.flush()
        _link(session, account_id, member, wallet)


def _link(
    session: Session, account_id: int, member: GroupMember, wallet: Wallet
) -> None:
    """Say that `wallet` is the Account's Contact Wallet for the Member, and
    give that Wallet to the Account's Drafts that were waiting for it: a
    Shared Expense the Member paid reached the Account as an Expense on a
    Contact Wallet it had not named yet (issue #141)."""
    session.add(
        MemberLink(account_id=account_id, member_id=member.id, wallet_id=wallet.id)
    )
    _give_wallet_to_waiting_drafts(session, account_id, member.id, wallet.id)


def _give_wallet_to_waiting_drafts(
    session: Session, account_id: int, member_id: int, wallet_id: int
) -> None:
    """The one place a Contact Wallet reaches the Account's Drafts that
    were waiting for it, whatever they came from: the Account had not named
    that Wallet yet, or a Restore replaced it (issues #141, #150). For a
    Draft from a Shared Expense it is the Wallet of an Expense the Member
    paid and the destination of a Transfer for the Member's Share in a
    bundle the Account paid (issue #142); a mirrored Draft has its own
    slot for it (`mirrors.give_wallet_to_waiting_mirrors`)."""
    waiting = (
        DraftTransaction.account_id == account_id,
        DraftTransaction.origin == DraftOrigin.SHARED_EXPENSE.value,
        DraftTransaction.contact_member_id == member_id,
    )
    session.execute(
        update(DraftTransaction)
        .where(
            *waiting,
            DraftTransaction.type == TransactionType.EXPENSE.value,
            DraftTransaction.wallet_id.is_(None),
        )
        .values(wallet_id=wallet_id)
    )
    session.execute(
        update(DraftTransaction)
        .where(
            *waiting,
            DraftTransaction.type == TransactionType.TRANSFER.value,
            DraftTransaction.destination_wallet_id.is_(None),
        )
        .values(destination_wallet_id=wallet_id)
    )
    # A mirrored Draft waits for the same answer (issue #146). Imported
    # here: the mirroring rules are built on this module.
    from app.services import mirrors

    mirrors.give_wallet_to_waiting_mirrors(session, account_id, member_id, wallet_id)


def link_new_members(session: Session, account_id: int, group: Group) -> None:
    """Catch the Account up with Members added by others since it last
    opened the Group (issue #140): the ones with a free name get their
    Contact Wallet silently, as on joining; the rest stay unresolved and
    are asked about. Called when the Account opens the Group — another
    Account's write never creates a Wallet in someone else's ledger."""
    if not _unlinked_members(session, account_id, group):
        return
    lock_group(session, group)
    _link_unmatched_members(session, account_id, group)
    session.commit()


def lock_group(session: Session, group: Group) -> None:
    """Serialise Member writes on one Group: the next position and the name
    check are read and written under this row lock."""
    session.scalar(select(Group.id).where(Group.id == group.id).with_for_update())


def _member_name_taken(
    session: Session, group_id: int, name: str, *, exclude_id: int | None = None
) -> bool:
    stmt = select(GroupMember.id).where(
        GroupMember.group_id == group_id,
        func.lower(GroupMember.name) == func.lower(name),
    )
    if exclude_id is not None:
        stmt = stmt.where(GroupMember.id != exclude_id)
    return session.scalar(stmt) is not None


def _new_member(
    session: Session, group: Group, name: str, *, account_id: int | None = None
) -> GroupMember:
    """Append a Member at the end of the Member order, claimed by
    `account_id` when given. The caller holds the Group lock."""
    if _member_name_taken(session, group.id, name):
        raise MemberNameTaken(name)
    last = session.scalar(
        select(func.max(GroupMember.position)).where(GroupMember.group_id == group.id)
    )
    member = GroupMember(
        group_id=group.id,
        name=name,
        position=(last if last is not None else -1) + 1,
        account_id=account_id,
    )
    session.add(member)
    session.flush()
    return member


def _append_member(
    session: Session, account_id: int, group: Group, *, name: str, wallet: Wallet
) -> GroupMember:
    """Append a Member at the end of the Member order and link it to the
    Account's Contact Wallet. The caller holds the Group lock."""
    member = _new_member(session, group, name)
    _link(session, account_id, member, wallet)
    return member


def _pickable_wallet(
    session: Session, account_id: int, group: Group, wallet_id: int
) -> Wallet:
    """One of the Account's Contact Wallets that may stand for a Member of
    the Group: owned (`scoping.NotOwned` otherwise), a Contact Wallet,
    active, and not already another Member of this Group — one Wallet is
    one person. Takes the Group lock."""
    wallet = scoping.owned_or_raise(session, Wallet, account_id, wallet_id)
    if wallet.type != WalletType.CONTACT.value:
        raise GroupRuleError(
            "Only a Contact Wallet can stand for a Member",
            code="member.wallet_not_contact",
        )
    if wallet.frozen:
        raise GroupRuleError("Frozen Wallets are read-only", code="wallet.frozen")
    lock_group(session, group)
    already = session.scalar(
        select(MemberLink.id)
        .join(GroupMember, GroupMember.id == MemberLink.member_id)
        .where(
            MemberLink.account_id == account_id,
            MemberLink.wallet_id == wallet.id,
            GroupMember.group_id == group.id,
        )
    )
    if already is not None:
        raise GroupRuleError(
            "This Contact Wallet is already a Member of the Group",
            code="member.wallet_taken",
        )
    return wallet


def add_member_from_wallet(
    session: Session, account_id: int, group: Group, wallet_id: int
) -> GroupMember:
    """Add a Member by picking one of the Account's Contact Wallets: the
    Member takes the Wallet's name and the Wallet is linked. A foreign or
    missing Wallet is `scoping.NotOwned`. One Wallet stands for one person,
    so it cannot be picked twice in the same Group."""
    wallet = _pickable_wallet(session, account_id, group, wallet_id)
    member = _append_member(session, account_id, group, name=wallet.name, wallet=wallet)
    session.commit()
    return member


def add_member_by_name(
    session: Session, account_id: int, group: Group, name: str
) -> GroupMember:
    """Add a Member by typing a name: a Contact Wallet with that name is
    created at once and linked, in the same database transaction. A name
    one of the Account's Contact Wallets already has is refused — the
    Account picks that Wallet instead, so two different people are never
    merged and nothing is linked silently (ADR-0038)."""
    existing = scoping.named_row(session, Wallet, account_id, name)
    if existing is not None:
        if existing.type == WalletType.CONTACT.value and not existing.frozen:
            raise ContactWalletExists(existing.name)
        raise WalletNameTaken(existing.name)
    lock_group(session, group)
    if _member_name_taken(session, group.id, name):
        raise MemberNameTaken(name)
    wallet = Wallet(account_id=account_id, name=name, type=WalletType.CONTACT.value)
    session.add(wallet)
    session.flush()
    member = _append_member(session, account_id, group, name=name, wallet=wallet)
    session.commit()
    return member


def join_group(
    session: Session,
    account_id: int,
    group: Group,
    *,
    member_id: int | None = None,
    name: str | None = None,
) -> GroupMember:
    """Join the Group through its invitation link (issue #140): claim the
    unclaimed Member `member_id`, or add oneself as a new Member under
    `name`. An Account that already claims a Member of the Group is
    refused — it is never two people in one Group. In the same database
    transaction the Account gets a Contact Wallet for every other Member
    whose name is free; the rest wait for its answer (ADR-0038). Then it
    is proposed a bundle of Drafts for every Shared Expense that already
    concerns its Member (issue #145)."""
    lock_group(session, group)
    if claims_member(session, account_id, group):
        raise GroupRuleError(
            "You are already a Member of this Group", code="group.already_member"
        )
    if member_id is not None:
        member = member_or_raise(session, group, member_id)
        if member.account_id is not None:
            raise GroupRuleError(
                "This Member is already claimed by an Account",
                code="member.already_claimed",
            )
        member.account_id = account_id
        # One's own Member has no Contact Wallet: a link kept from an
        # earlier stay in the Group ends with the claim.
        session.execute(
            delete(MemberLink).where(
                MemberLink.account_id == account_id, MemberLink.member_id == member.id
            )
        )
        session.flush()
    else:
        assert name is not None
        member = _new_member(session, group, name, account_id=account_id)
    _link_unmatched_members(session, account_id, group)
    # A late claim (issue #145): the Shared Expenses that already name the
    # Member reach the Account as Drafts, after its Contact Wallets exist.
    # Imported here: the Shared Expense rules are built on this module.
    from app.services import shared_expenses

    shared_expenses.propose_history(session, group, member)
    session.commit()
    return member


def _release_claim(session: Session, account_id: int, group_id: int) -> None:
    """Release the Account's claim in one Group (issue #145, ADR-0037).
    The Member stays, unclaimed, with its Shares and payments. The Account
    loses its pending Drafts that came from the Group — a proposal it can
    no longer see the source of — and nothing else: its Wallets and
    Transactions are its own, and its links are kept, so that the same
    Contact Wallets stand for the same people if it comes back. A link in
    a Group the Account is not in says nothing by itself; it still names
    the person while the two share another Group (`mirrors`). A Group nobody
    claims a Member of any more is removed: that is the only way a Group
    ends, and no Wallet or Transaction goes with it. The caller commits."""
    session.scalar(select(Group.id).where(Group.id == group_id).with_for_update())
    others = set(others_in_group(session, group_id, account_id))
    session.execute(
        update(GroupMember)
        .where(GroupMember.group_id == group_id, GroupMember.account_id == account_id)
        .values(account_id=None)
    )
    session.execute(
        delete(DraftTransaction).where(
            DraftTransaction.account_id == account_id,
            DraftTransaction.shared_expense_id.in_(
                select(SharedExpense.id).where(SharedExpense.group_id == group_id)
            ),
        )
    )
    # Mirroring lasts while two Accounts share a Group (issue #146). With
    # those this was the last one shared, it has stopped: the mirrors still
    # pending between them go, both ways — they have no Discard, and their
    # author could no longer be asked to withdraw them.
    from app.services import mirrors  # built on this module

    mirrors.drop_pending_between(
        session, account_id, others - accounts_sharing_a_group(session, account_id)
    )
    still_claimed = session.scalar(
        select(GroupMember.id)
        .where(GroupMember.group_id == group_id, GroupMember.account_id.is_not(None))
        .limit(1)
    )
    if still_claimed is None:
        # The Shared Expenses go first: they and their Shares hold the
        # Members with a key that refuses a Member's delete. The rest of
        # the Group goes by the schema's cascades; Transactions that came
        # from its Shared Expenses stay and forget them.
        session.execute(delete(SharedExpense).where(SharedExpense.group_id == group_id))
        session.execute(delete(Group).where(Group.id == group_id))


def leave_group(session: Session, account_id: int, group: Group) -> None:
    """Leave the Group by releasing one's claim (issue #145): from here on
    the Group is as foreign to the Account as any other."""
    _release_claim(session, account_id, group.id)
    session.commit()


def release_all_claims(session: Session, account_id: int) -> None:
    """What deleting an Account means for its Groups (issue #145): every
    claim is released as by leaving, so a Group it was the last Account of
    is removed with it. The caller deletes the Account and commits."""
    group_ids = session.scalars(
        select(GroupMember.group_id)
        .where(GroupMember.account_id == account_id)
        .order_by(GroupMember.group_id)
    ).all()
    for group_id in group_ids:
        _release_claim(session, account_id, group_id)


def resolve_member_link(
    session: Session,
    account_id: int,
    group: Group,
    member: GroupMember,
    *,
    wallet_id: int | None = None,
    name: str | None = None,
) -> None:
    """Answer the question of an unresolved Member (ADR-0038): the same
    person as one of the Account's Contact Wallets (`wallet_id`, linked as
    it is), or someone else, who gets a new Contact Wallet under `name`.
    The Member keeps its name in the Group either way."""
    if member.account_id == account_id:
        raise GroupRuleError("Your own Member has no Contact Wallet", code="member.own")
    link = session.scalar(
        select(MemberLink).where(
            MemberLink.account_id == account_id, MemberLink.member_id == member.id
        )
    )
    if link is not None and link.wallet_id is not None:
        raise GroupRuleError(
            "This Member already has a Contact Wallet", code="member.resolved"
        )
    if wallet_id is not None:
        wallet = _pickable_wallet(session, account_id, group, wallet_id)
    else:
        assert name is not None
        lock_group(session, group)
        if scoping.name_is_taken(session, Wallet, account_id, name):
            raise WalletNameTaken(name)
        wallet = Wallet(account_id=account_id, name=name, type=WalletType.CONTACT.value)
        session.add(wallet)
        session.flush()
    if link is not None:
        # The question a Restore left open (issue #150) is answered in place.
        link.wallet_id = wallet.id
        _give_wallet_to_waiting_drafts(session, account_id, member.id, wallet.id)
    else:
        _link(session, account_id, member, wallet)
    session.commit()


def relink_after_restore(
    session: Session, account_id: int, restored_contact_wallets: dict[str, int]
) -> None:
    """Re-attach the Account's Groups to the Wallets a Restore has just
    rebuilt (issue #150, ADR-0030/0037). A Restore replaces the Account's
    own data and nothing shared: the claims are untouched, and only the
    Account's own links are rewritten here. Each other Member of a Group
    the Account is in is linked to the restored Contact Wallet of the same
    name (`restored_contact_wallets`, lowercased name to new id); a Member
    with none keeps a link with no Wallet, so that the Account is asked
    and no Wallet is created for it silently. Links in a Group the Account
    is no longer in are dropped. The caller commits, with the Restore."""
    session.execute(delete(MemberLink).where(MemberLink.account_id == account_id))
    others = session.scalars(
        select(GroupMember).where(
            GroupMember.group_id.in_(groups_of(account_id)),
            GroupMember.account_id.is_distinct_from(account_id),
        )
    )
    for member in others:
        wallet_id = restored_contact_wallets.get(member.name.lower())
        session.add(
            MemberLink(account_id=account_id, member_id=member.id, wallet_id=wallet_id)
        )
        if wallet_id is not None:
            # A pending Draft from a Shared Expense lost its Contact Wallet
            # with the Wallets the Restore replaced (issue #141).
            session.flush()
            _give_wallet_to_waiting_drafts(session, account_id, member.id, wallet_id)


def groups_by_wallet(session: Session, account_id: int) -> dict[int, list[Group]]:
    """For each of the Account's Contact Wallets that stands for a Member,
    the Groups its person is in — only Groups the Account itself is in, so
    a Group it left says nothing. Oldest Group first."""
    rows = session.execute(
        select(MemberLink.wallet_id, Group)
        .join(GroupMember, GroupMember.id == MemberLink.member_id)
        .join(Group, Group.id == GroupMember.group_id)
        .where(
            MemberLink.account_id == account_id,
            MemberLink.wallet_id.is_not(None),
            Group.id.in_(groups_of(account_id)),
        )
        .order_by(Group.id)
    ).all()
    by_wallet: dict[int, list[Group]] = {}
    for wallet_id, group in rows:
        by_wallet.setdefault(wallet_id, []).append(group)
    return by_wallet


def member_or_raise(session: Session, group: Group, member_id: int) -> GroupMember:
    """The Group's Member, or `NotInGroup` — a Member of another Group is as
    absent as one that does not exist."""
    member = session.get(GroupMember, member_id)
    if member is None or member.group_id != group.id:
        raise NotInGroup()
    return member


def rename_member(
    session: Session, group: Group, member: GroupMember, new_name: str
) -> GroupMember:
    """Rename a Member in the Group. No Contact Wallet is renamed: each
    Account's Wallet for the Member is its own (ADR-0038)."""
    lock_group(session, group)
    if _member_name_taken(session, group.id, new_name, exclude_id=member.id):
        raise MemberNameTaken(new_name)
    member.name = new_name
    session.commit()
    return member


def remove_member(session: Session, group: Group, member: GroupMember) -> None:
    """Remove a Member and every Account's link to it; the Contact Wallets
    stay (ADR-0038: nothing removes them). A claimed Member is not removed:
    an Account leaves by releasing its claim, and a Group must keep a
    claimer to exist for anyone. Neither is a Member with a Share or a
    payment in a Shared Expense: what the Group shows never loses a person
    (issue #141). A deleted Shared Expense appears in the Group for nobody
    and so holds nobody (issue #143): its row only stays for the Accounts
    that still have its Transactions to remove, and forgets the Member. The
    remaining positions are left as they are — the Member order is
    stable."""
    if member.account_id is not None:
        raise GroupRuleError(
            "A Member claimed by an Account cannot be removed", code="member.claimed"
        )
    lock_group(session, group)
    named = or_(SharedExpense.payer_member_id == member.id, Share.member_id == member.id)
    in_history = session.scalar(
        select(SharedExpense.id)
        .outerjoin(Share, Share.shared_expense_id == SharedExpense.id)
        .where(
            SharedExpense.group_id == group.id,
            SharedExpense.deleted_at.is_(None),
            named,
        )
        .limit(1)
    )
    if in_history is not None:
        raise GroupRuleError(
            "A Member with a Share or a payment in a Shared Expense cannot be removed",
            code="member.in_history",
        )
    deleted = select(SharedExpense.id).where(
        SharedExpense.group_id == group.id, SharedExpense.deleted_at.is_not(None)
    )
    session.execute(
        delete(Share).where(
            Share.member_id == member.id, Share.shared_expense_id.in_(deleted)
        )
    )
    session.execute(
        update(SharedExpense)
        .where(
            SharedExpense.payer_member_id == member.id,
            SharedExpense.deleted_at.is_not(None),
        )
        .values(payer_member_id=None)
    )
    session.delete(member)
    session.commit()
