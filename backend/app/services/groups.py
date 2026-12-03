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
"""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Group, GroupMember, MemberLink, Wallet, WalletType
from app.services import scoping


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


class GroupRuleError(Exception):
    """A Group rule was broken; the message says which."""


@dataclass(frozen=True)
class MemberView:
    """A Member as one Account sees it: the shared row plus that Account's
    own Contact Wallet for it, if it has said which."""

    member: GroupMember
    wallet_id: int | None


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


def list_groups(session: Session, account_id: int) -> list[tuple[Group, int]]:
    """The Groups the Account has a claim in, oldest first, each with its
    Member count."""
    mine = select(GroupMember.group_id).where(GroupMember.account_id == account_id)
    rows = session.execute(
        select(Group, func.count(GroupMember.id))
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(Group.id.in_(mine))
        .group_by(Group.id)
        .order_by(Group.id)
    ).all()
    return [(group, int(count)) for group, count in rows]


def create_group(
    session: Session, account_id: int, *, name: str, member_name: str
) -> Group:
    """Create a Group whose first Member is the creator, claimed by their
    Account — the claim is what makes the Group visible to them at all."""
    group = Group(name=name)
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


def members_for(session: Session, account_id: int, group: Group) -> list[MemberView]:
    """The Group's Members in Member order, each with the Account's own
    Contact Wallet for it."""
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
    return [MemberView(member=member, wallet_id=wallet_id) for member, wallet_id in rows]


def _lock_group(session: Session, group: Group) -> None:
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


def _append_member(
    session: Session, account_id: int, group: Group, *, name: str, wallet: Wallet
) -> GroupMember:
    """Append a Member at the end of the Member order and link it to the
    Account's Contact Wallet. The caller holds the Group lock."""
    if _member_name_taken(session, group.id, name):
        raise MemberNameTaken(name)
    last = session.scalar(
        select(func.max(GroupMember.position)).where(GroupMember.group_id == group.id)
    )
    member = GroupMember(
        group_id=group.id, name=name, position=(last if last is not None else -1) + 1
    )
    session.add(member)
    session.flush()
    session.add(
        MemberLink(account_id=account_id, member_id=member.id, wallet_id=wallet.id)
    )
    return member


def add_member_from_wallet(
    session: Session, account_id: int, group: Group, wallet_id: int
) -> GroupMember:
    """Add a Member by picking one of the Account's Contact Wallets: the
    Member takes the Wallet's name and the Wallet is linked. A foreign or
    missing Wallet is `scoping.NotOwned`. One Wallet stands for one person,
    so it cannot be picked twice in the same Group."""
    wallet = scoping.owned_or_raise(session, Wallet, account_id, wallet_id)
    if wallet.type != WalletType.CONTACT.value:
        raise GroupRuleError("Only a Contact Wallet can stand for a Member")
    if wallet.frozen:
        raise GroupRuleError("Frozen Wallets are read-only")
    _lock_group(session, group)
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
        raise GroupRuleError("This Contact Wallet is already a Member of the Group")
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
    _lock_group(session, group)
    if _member_name_taken(session, group.id, name):
        raise MemberNameTaken(name)
    wallet = Wallet(account_id=account_id, name=name, type=WalletType.CONTACT.value)
    session.add(wallet)
    session.flush()
    member = _append_member(session, account_id, group, name=name, wallet=wallet)
    session.commit()
    return member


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
    _lock_group(session, group)
    if _member_name_taken(session, group.id, new_name, exclude_id=member.id):
        raise MemberNameTaken(new_name)
    member.name = new_name
    session.commit()
    return member


def remove_member(session: Session, group: Group, member: GroupMember) -> None:
    """Remove a Member and every Account's link to it; the Contact Wallets
    stay (ADR-0038: nothing removes them). A claimed Member is not removed:
    an Account leaves by releasing its claim, and a Group must keep a
    claimer to exist for anyone. The remaining positions are left as they
    are — the Member order is stable."""
    if member.account_id is not None:
        raise GroupRuleError(
            "A Member claimed by an Account cannot be removed"
        )
    _lock_group(session, group)
    session.delete(member)
    session.commit()
