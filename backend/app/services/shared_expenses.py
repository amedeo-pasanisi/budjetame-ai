"""Shared Expense rules (issues #141, #142, ADR-0039). Called by the HTTP
layer; never from tests.

A Shared Expense is shared data: who paid, how much, and each Member's
Share. It never writes into a ledger by itself. Writing one brings the side
of every Account in the Group in line, in one database transaction:

- `bundle_for` says which Transactions a Shared Expense means for one
  Member's own ledger — the payer's: an Expense for their own Share plus a
  Transfer to each other Member's Contact Wallet; anyone else's: one
  Expense on the payer's Contact Wallet;
- `_sync_side` turns that into rows for one Account: Transactions at once
  when it is that Account's own hand (the author who paid picks the Wallet
  and Category in the form), Draft Transactions otherwise — nothing
  another Account does ever creates a Transaction (ADR-0039). Entered on
  behalf of another Member, that goes for the author too: nobody's ledger
  is written on Save, and the paying Account gets its bundle as Drafts
  it Approves whole (`draft_transactions.approve_bundle`, issue #142).

Money is split in integer cents and stored in the ledger's own
representation; Shares always sum to the amount.
"""

import enum
from dataclasses import dataclass
from datetime import date as DateObj, datetime, timezone
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, aliased

from app.dates import to_rome_day
from app.models import (
    DraftOrigin,
    DraftPurpose,
    DraftTransaction,
    Group,
    GroupMember,
    MemberLink,
    Share,
    SharedExpense,
    Transaction,
    TransactionType,
    Wallet,
    WalletType,
)
from app.services import groups as group_service
from app.services import scoping
from app.services.rules import RuleError
from app.services.transactions import (
    create_transaction,
    remove_transaction,
    rewrite_transaction,
)

_CENT = Decimal("0.01")


class SharedExpenseRuleError(RuleError):
    """A Shared Expense rule was broken; the message says which."""


class SideState(str, enum.Enum):
    """Where one Member's side of a Shared Expense stands (issue #144): the
    one word an Account learns about another Account's ledger (ADR-0037)."""

    PENDING = "pending"
    APPROVED = "approved"
    NOT_CONCERNED = "not_concerned"
    UNCLAIMED = "unclaimed"


@dataclass(frozen=True)
class BundleLine:
    """One Transaction a Shared Expense means for a Member's ledger.
    `contact_member_id` is the Member whose Contact Wallet the line touches:
    the Wallet of an Expense someone else paid, the destination of a
    Transfer. None is an Expense on a Wallet of one's own."""

    type: TransactionType
    amount: Decimal
    contact_member_id: int | None


@dataclass(frozen=True)
class SharedExpenseView:
    """A Shared Expense with its Shares in Member order."""

    shared_expense: SharedExpense
    shares: list[Share]

    @property
    def payer_member_id(self) -> int:
        """Who paid. Only a deleted Shared Expense can have forgotten it,
        and a deleted one is never listed."""
        payer = self.shared_expense.payer_member_id
        assert payer is not None
        return payer


@dataclass(frozen=True)
class TallyRow:
    """One pair's Group Tally: above zero when `member_id` paid more for
    `other_member_id`'s Shares than the reverse."""

    member_id: int
    other_member_id: int
    amount: Decimal


@dataclass(frozen=True)
class DraftProvenance:
    """What a Draft that came from a Shared Expense says about where it
    came from: the Group, the Member who entered it — a name, never an
    Account (ADR-0037) — and the name of the Member whose Contact Wallet
    the line touches, None for the payer's own Expense (issue #142)."""

    group_id: int
    group_name: str
    entered_by: str | None
    contact_name: str | None = None
    # The Member who last changed it (issue #143): the one behind a
    # replacement or a removal.
    changed_by: str | None = None


def bundle_key(shared_expense_id: int) -> str:
    """The key the Drafts of one Shared Expense share for one Account."""
    return f"shared-expense:{shared_expense_id}"


def split_equally(amount: Decimal, member_ids: list[int]) -> dict[int, Decimal]:
    """An equal split: each Share floored to the cent, the leftover cents
    one each in the order given — which must be the Group's Member order,
    so every device and every correction lands them on the same people."""
    cents = int(amount / _CENT)
    base, rest = divmod(cents, len(member_ids))
    return {
        member_id: (base + (1 if index < rest else 0)) * _CENT
        for index, member_id in enumerate(member_ids)
    }


def bundle_for(
    shared_expense: SharedExpense, shares: dict[int, Decimal], member_id: int
) -> list[BundleLine]:
    """The Transactions one Shared Expense means for one Member's own
    ledger (ADR-0039). `shares` is in Member order. A deleted Shared
    Expense means none; so does one that Member neither paid nor has a
    Share in."""
    if shared_expense.deleted_at is not None:
        return []
    own = shares.get(member_id)
    if shared_expense.payer_member_id == member_id:
        lines = []
        if own:
            lines.append(BundleLine(TransactionType.EXPENSE, own, None))
        lines.extend(
            BundleLine(TransactionType.TRANSFER, share, other)
            for other, share in shares.items()
            if other != member_id
        )
        return lines
    if not own:
        return []
    return [BundleLine(TransactionType.EXPENSE, own, shared_expense.payer_member_id)]


def _contact_wallets(session: Session, account_id: int, group: Group) -> dict[int, int]:
    """For one Account, the Contact Wallet that stands for each Member of
    the Group it has said so for (ADR-0038). A link with no Wallet — the
    question a Restore left open (issue #150) — is no Wallet yet."""
    rows = session.execute(
        select(MemberLink.member_id, MemberLink.wallet_id)
        .join(GroupMember, GroupMember.id == MemberLink.member_id)
        .where(
            MemberLink.account_id == account_id,
            MemberLink.wallet_id.is_not(None),
            GroupMember.group_id == group.id,
        )
    ).all()
    return {
        member_id: wallet_id for member_id, wallet_id in rows if wallet_id is not None
    }


def transactions_from(
    session: Session, account_id: int, shared_expense_id: int
) -> list[Transaction]:
    """The Account's Transactions that came from a Shared Expense — what it
    Approved, or wrote by its own hand — oldest first."""
    return list(
        session.scalars(
            select(Transaction)
            .where(
                Transaction.account_id == account_id,
                Transaction.shared_expense_id == shared_expense_id,
            )
            .order_by(Transaction.id)
        )
    )


def paying_wallet_of(session: Session, transactions: list[Transaction]) -> int | None:
    """The Wallet of its own an Account paid a Shared Expense with, read
    from the Transactions it has for it: the source of a Transfer, or the
    Wallet of an Expense that is not a Contact Wallet. None when it did not
    pay — its one Expense sits on the payer's Contact Wallet."""
    for transaction in transactions:
        if transaction.type == TransactionType.TRANSFER.value:
            return transaction.source_wallet_id
    for transaction in transactions:
        if transaction.wallet_id is None:
            continue
        wallet = session.get(Wallet, transaction.wallet_id)
        if wallet is not None and wallet.type != WalletType.CONTACT.value:
            return wallet.id
    return None


@dataclass(frozen=True)
class LedgerLine:
    """One Transaction an Account's ledger is to hold for a Shared Expense,
    with its Wallets settled: a `BundleLine` after the Account's own
    choices. `category_id` and `description` are what a new Transaction
    gets; a Transaction that is already there keeps its own unless
    `bring_in_line` is told otherwise."""

    type: str
    amount: Decimal
    day: str
    wallet_id: int | None = None
    source_wallet_id: int | None = None
    destination_wallet_id: int | None = None
    category_id: int | None = None
    description: str | None = None


def bring_in_line(
    session: Session,
    account_id: int,
    shared_expense_id: int,
    held: list[Transaction],
    lines: list[LedgerLine],
    *,
    described_as: str | None = None,
) -> list[Transaction]:
    """Make the Transactions an Account holds for a Shared Expense (`held`)
    say what `lines` say, changing as little as possible (issue #143): a
    line the Account already has a Transaction for — its Expense; its
    Transfer to the same Contact Wallet — changes that Transaction in
    place, so its Geographic Location, Recurring link, Description and
    Category stay the Account's own, and a Transaction that already says
    what its line says is not touched. Only a line with nothing to become
    is created, and only a Transaction no line wants is removed.

    A line's Category, when it has one, is the Account's choice in this
    very write and replaces the old one. The Description follows the Shared
    Expense only where the Account had left it as the Shared Expense's:
    `described_as` is what that was before this write. Answers the
    Transactions in the order of `lines`. The caller commits."""
    left = list(held)
    pairs: list[tuple[LedgerLine, Transaction | None]] = []
    for line in lines:
        found = next(
            (
                transaction
                for transaction in left
                if transaction.type == line.type
                and (
                    line.type != TransactionType.TRANSFER.value
                    or transaction.destination_wallet_id == line.destination_wallet_id
                )
            ),
            None,
        )
        if found is not None:
            left.remove(found)
        pairs.append((line, found))
    for transaction in left:
        remove_transaction(session, transaction)
    session.flush()
    transactions = []
    for line, found in pairs:
        if found is None:
            found = create_transaction(
                session,
                account_id,
                type=line.type,
                amount=line.amount,
                date=line.day,
                wallet_id=line.wallet_id,
                source_wallet_id=line.source_wallet_id,
                destination_wallet_id=line.destination_wallet_id,
                category_id=line.category_id,
                description=line.description,
                shared_expense_id=shared_expense_id,
                commit=False,
            )
        else:
            rewrite_transaction(
                session,
                account_id,
                found,
                amount=line.amount,
                date=line.day,
                wallet_id=line.wallet_id,
                source_wallet_id=line.source_wallet_id,
                destination_wallet_id=line.destination_wallet_id,
                category_id=line.category_id,
                description=(
                    line.description
                    if described_as is not None and found.description == described_as
                    else None
                ),
            )
        transactions.append(found)
    return transactions


def _members_by_id(session: Session, group: Group) -> dict[int, GroupMember]:
    """The Group's Members by id, in Member order."""
    return {member.id: member for member in _members_in_order(session, group)}


def _shares_or_raise(
    members: dict[int, GroupMember],
    amount: Decimal,
    payer_member_id: int,
    member_ids: list[int] | None,
    typed_shares: dict[int, Decimal] | None,
) -> dict[int, Decimal]:
    """Each Member's Share, in Member order, for an equal split among
    `member_ids` or for `typed_shares` — which must sum to the amount. A
    payer or Member of another Group is `NotInGroup`."""
    chosen = set(typed_shares if typed_shares is not None else member_ids or ())
    for member_id in (payer_member_id, *chosen):
        if member_id not in members:
            raise group_service.NotInGroup()
    if not chosen:
        raise SharedExpenseRuleError(
            "Choose at least one Member it was for", code="shared_expense.no_members"
        )
    in_order = [member_id for member_id in members if member_id in chosen]
    if typed_shares is not None:
        if sum(typed_shares.values()) != amount:
            raise SharedExpenseRuleError(
                "The Shares must sum to the amount", code="shared_expense.shares_sum"
            )
        shares = {member_id: typed_shares[member_id] for member_id in in_order}
    else:
        shares = split_equally(amount, in_order)
    if any(share <= 0 for share in shares.values()):
        raise SharedExpenseRuleError(
            "The amount is too small to give every Member a Share",
            code="shared_expense.amount_too_small",
        )
    return shares


def _sync_every_side(
    session: Session,
    group: Group,
    shared_expense: SharedExpense,
    shares: dict[int, Decimal],
    members: dict[int, GroupMember],
    *,
    actor_account_id: int | None,
    wallet_id: int | None = None,
    category_id: int | None = None,
    described_as: str | None = None,
) -> None:
    """`_sync_side` for every Account claiming a Member of the Group."""
    for member in members.values():
        if member.account_id is None:
            continue
        _sync_side(
            session,
            group,
            shared_expense,
            shares,
            member,
            members,
            actor_account_id=actor_account_id,
            wallet_id=wallet_id,
            category_id=category_id,
            described_as=described_as,
        )


def _sync_side(
    session: Session,
    group: Group,
    shared_expense: SharedExpense,
    shares: dict[int, Decimal],
    member: GroupMember,
    members: dict[int, GroupMember],
    *,
    actor_account_id: int | None,
    wallet_id: int | None = None,
    category_id: int | None = None,
    described_as: str | None = None,
) -> None:
    """Bring one claiming Account's side of a Shared Expense in line
    (ADR-0039). Its pending Drafts for it are dropped first, so a side
    still pending follows a correction and goes with a deletion by itself.

    The write is that Account's own hand when it made it and either paid
    or already has Transactions for the Shared Expense (issue #143): those
    then change at once and in place (`bring_in_line`) — onto `wallet_id`
    and `category_id` where the form says so, and otherwise keeping the
    paying Wallet, Category and everything else the Account had on them.
    `described_as` is the Shared Expense's Description before a correction.

    Otherwise the Account is only ever proposed a bundle of Drafts: new
    when it has no Transactions for the Shared Expense yet, a replacement
    when it has, and a removal — one Draft per Transaction to remove — when
    it has and the Shared Expense no longer means anything for it.
    `actor_account_id` is None when nobody's hand is behind the write (a
    late claim). The caller holds the Group lock and commits."""
    account_id = member.account_id
    assert account_id is not None  # only claimed Members have a side
    want = bundle_for(shared_expense, shares, member.id)
    approved = transactions_from(session, account_id, shared_expense.id)
    has = bool(approved)
    session.execute(
        delete(DraftTransaction).where(
            DraftTransaction.account_id == account_id,
            DraftTransaction.shared_expense_id == shared_expense.id,
        )
    )
    contacts = _contact_wallets(session, account_id, group)
    day = shared_expense.date.isoformat()
    is_payer = shared_expense.payer_member_id == member.id
    kept_category_id = next(
        (
            transaction.category_id
            for transaction in approved
            if transaction.type == TransactionType.EXPENSE.value
        ),
        None,
    )
    if account_id == actor_account_id and (has or is_payer):
        if wallet_id is None:
            wallet_id = paying_wallet_of(session, approved)
        paying: Wallet | None = None
        if is_payer and want:
            if wallet_id is None:
                raise SharedExpenseRuleError(
                    "Choose the Wallet you paid with", code="paying_wallet.missing"
                )
            paying = scoping.owned_or_raise(session, Wallet, account_id, wallet_id)
            if paying.type == WalletType.CONTACT.value:
                raise SharedExpenseRuleError(
                    "The paying Wallet must be one of your own, not a Contact Wallet",
                    code="paying_wallet.contact",
                )
        lines = []
        for line in want:
            contact_wallet_id = None
            if line.contact_member_id is not None:
                contact_wallet_id = contacts.get(line.contact_member_id)
                if contact_wallet_id is None:
                    name = members[line.contact_member_id].name
                    raise SharedExpenseRuleError(
                        f"Say which of your Contact Wallets {name} is before "
                        "splitting with them",
                        code="shared_expense.member_unresolved",
                        name=name,
                    )
            if line.type is TransactionType.EXPENSE:
                lines.append(
                    LedgerLine(
                        type=line.type.value,
                        amount=line.amount,
                        day=day,
                        wallet_id=contact_wallet_id if paying is None else paying.id,
                        category_id=category_id,
                        description=shared_expense.description,
                    )
                )
                continue
            assert paying is not None  # only a payer's bundle has Transfers
            lines.append(
                LedgerLine(
                    type=line.type.value,
                    amount=line.amount,
                    day=day,
                    source_wallet_id=paying.id,
                    destination_wallet_id=contact_wallet_id,
                    description=shared_expense.description,
                )
            )
        bring_in_line(
            session,
            account_id,
            shared_expense.id,
            approved,
            lines,
            described_as=described_as,
        )
        return
    if not want and not has:
        return
    purpose = (
        DraftPurpose.NEW
        if not has
        else DraftPurpose.REPLACEMENT
        if want
        else DraftPurpose.REMOVAL
    )
    if purpose is DraftPurpose.REMOVAL:
        # A removal has nothing to create, so it says what it removes: one
        # Draft per Transaction, with that Transaction's own fields. The
        # rows also keep the side reading as pending until the Approve.
        for transaction in approved:
            session.add(
                DraftTransaction(
                    account_id=account_id,
                    type=transaction.type,
                    amount=transaction.amount,
                    date=DateObj.fromisoformat(to_rome_day(transaction.date)),
                    wallet_id=transaction.wallet_id,
                    source_wallet_id=transaction.source_wallet_id,
                    destination_wallet_id=transaction.destination_wallet_id,
                    category_id=transaction.category_id,
                    description=transaction.description,
                    origin=DraftOrigin.SHARED_EXPENSE.value,
                    shared_expense_id=shared_expense.id,
                    bundle_key=bundle_key(shared_expense.id),
                    purpose=purpose.value,
                )
            )
        return
    for line in want:
        # The payer's own Wallet is theirs to choose, once for the whole
        # bundle, at Approve (issue #142): it stays empty here. A Contact
        # Wallet the Account has not named yet (an unresolved Member) is
        # left missing too: `group_service` fills it in when the Account
        # answers. Another Account's write never creates a Wallet.
        contact_wallet_id = (
            contacts.get(line.contact_member_id)
            if line.contact_member_id is not None
            else None
        )
        is_transfer = line.type is TransactionType.TRANSFER
        session.add(
            DraftTransaction(
                account_id=account_id,
                type=line.type.value,
                amount=line.amount,
                date=shared_expense.date,
                wallet_id=None if is_transfer else contact_wallet_id,
                destination_wallet_id=contact_wallet_id if is_transfer else None,
                description=shared_expense.description,
                # A replacement's Expense starts from the Category the
                # Account chose for the one it replaces.
                category_id=None if is_transfer else kept_category_id,
                contact_member_id=line.contact_member_id,
                origin=DraftOrigin.SHARED_EXPENSE.value,
                shared_expense_id=shared_expense.id,
                bundle_key=bundle_key(shared_expense.id),
                purpose=purpose.value,
            )
        )


def create_shared_expense(
    session: Session,
    account_id: int,
    group: Group,
    *,
    date: str,
    amount: Decimal,
    description: str,
    payer_member_id: int,
    member_ids: list[int] | None = None,
    typed_shares: dict[int, Decimal] | None = None,
    wallet_id: int | None = None,
    category_id: int | None = None,
) -> SharedExpense:
    """Enter a Shared Expense any Member paid (issues #141, #142), split
    equally among `member_ids` or as `typed_shares` (Member id to Share),
    which must sum exactly to the amount — the payer in or out either way.
    In one database transaction: the Shared Expense, its Shares, and every
    claiming Account's side. When the author paid, their own Transactions
    are written on `wallet_id` with `category_id`; entered on someone's
    behalf, nothing is written to any ledger and the author too gets a
    Draft (`wallet_id` and `category_id` are then not used). A Member of
    another Group is `NotInGroup`; a foreign Wallet or Category
    `scoping.NotOwned`; a rule of the ledger the author's Transactions
    break `TransactionRuleError`. On any of them nothing is written."""
    try:
        group_service.lock_group(session, group)
        members = _members_by_id(session, group)
        shares = _shares_or_raise(
            members, amount, payer_member_id, member_ids, typed_shares
        )
        author = next(m for m in members.values() if m.account_id == account_id)
        shared_expense = SharedExpense(
            group_id=group.id,
            date=DateObj.fromisoformat(date),
            amount=amount,
            description=description,
            payer_member_id=payer_member_id,
            entered_by_member_id=author.id,
            changed_by_member_id=author.id,
        )
        session.add(shared_expense)
        session.flush()
        for member_id, share in shares.items():
            session.add(
                Share(
                    shared_expense_id=shared_expense.id,
                    member_id=member_id,
                    amount=share,
                )
            )
        _sync_every_side(
            session,
            group,
            shared_expense,
            shares,
            members,
            actor_account_id=account_id,
            wallet_id=wallet_id,
            category_id=category_id,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return shared_expense


def _side_stands(
    session: Session,
    account_id: int,
    group: Group,
    shared_expense: SharedExpense,
    shares: dict[int, Decimal],
    member: GroupMember,
) -> bool:
    """Whether the Transactions an Account holds for a Shared Expense are
    still what it means for the Member: the same lines — type, amount, day
    and the Contact Wallet each touches. The Description, the Category and
    the paying Wallet are the Account's own and say nothing here. A Contact
    Wallet the Account has not named for a Member matches any."""
    contacts = _contact_wallets(session, account_id, group)
    day = shared_expense.date.isoformat()
    want = list(
        (
            line.type.value,
            line.amount,
            day,
            contacts.get(line.contact_member_id)
            if line.contact_member_id is not None
            else None,
            line.contact_member_id is not None,
        )
        for line in bundle_for(shared_expense, shares, member.id)
    )
    held = []
    for transaction in transactions_from(session, account_id, shared_expense.id):
        wallet_id = (
            transaction.destination_wallet_id
            if transaction.type == TransactionType.TRANSFER.value
            else transaction.wallet_id
        )
        wallet = session.get(Wallet, wallet_id) if wallet_id is not None else None
        on_contact = wallet is not None and wallet.type == WalletType.CONTACT.value
        held.append(
            (
                transaction.type,
                transaction.amount,
                to_rome_day(transaction.date),
                wallet_id if on_contact else None,
                on_contact,
            )
        )
    held.sort(key=lambda line: (line[0], line[1], line[2], line[4], line[3] or 0))
    want.sort(key=lambda line: (line[0], line[1], line[2], line[4], line[3] or 0))
    if len(held) != len(want):
        return False
    return all(
        have[:3] == wanted[:3]
        and have[4] == wanted[4]
        and (wanted[3] is None or have[3] == wanted[3])
        for have, wanted in zip(held, want)
    )


def propose_history(session: Session, group: Group, member: GroupMember) -> None:
    """A late claim (issue #145, ADR-0039): the Account that has just
    claimed `member` is brought in line with the Group's history by
    `_sync_side` with nobody's hand behind it, so nothing is ever written
    to its ledger — it is only proposed bundles:

    - a new one for every Shared Expense that already concerns the Member,
      exactly as if it had been entered with the Member claimed;
    - for an Account that Approved, left and came back: nothing where its
      Transactions still say what the Shared Expense means for the Member,
      a replacement where it was corrected meanwhile, a removal where it
      was deleted or no longer gives the Member a Share.

    A deleted Shared Expense the Account holds nothing for is skipped. The
    caller holds the Group lock and commits."""
    account_id = member.account_id
    assert account_id is not None  # a claim was just made
    members = _members_by_id(session, group)
    held = set(
        session.scalars(
            select(Transaction.shared_expense_id).where(
                Transaction.account_id == account_id,
                Transaction.shared_expense_id.is_not(None),
            )
        )
    )
    # Oldest first, so the bundles are listed in the order they were entered.
    for view in reversed(shared_expenses_of(session, group)):
        shares = {share.member_id: share.amount for share in view.shares}
        if view.shared_expense.id in held and _side_stands(
            session, account_id, group, view.shared_expense, shares, member
        ):
            continue
        _sync_side(
            session,
            group,
            view.shared_expense,
            shares,
            member,
            members,
            actor_account_id=None,
        )
    deleted = session.scalars(
        select(SharedExpense)
        .where(
            SharedExpense.group_id == group.id,
            SharedExpense.deleted_at.is_not(None),
            SharedExpense.id.in_(held),
        )
        .order_by(SharedExpense.id)
    )
    for shared_expense in deleted:
        _sync_side(
            session, group, shared_expense, {}, member, members, actor_account_id=None
        )


def shared_expense_or_raise(
    session: Session, group: Group, shared_expense_id: int
) -> SharedExpense:
    """A Shared Expense of this Group, or `NotInGroup` — for one of another
    Group, a missing one and a deleted one alike (ADR-0037)."""
    shared_expense = session.get(SharedExpense, shared_expense_id)
    if (
        shared_expense is None
        or shared_expense.group_id != group.id
        or shared_expense.deleted_at is not None
    ):
        raise group_service.NotInGroup()
    return shared_expense


def correct_shared_expense(
    session: Session,
    account_id: int,
    group: Group,
    shared_expense: SharedExpense,
    *,
    date: str,
    amount: Decimal,
    description: str,
    payer_member_id: int,
    member_ids: list[int] | None = None,
    typed_shares: dict[int, Decimal] | None = None,
    wallet_id: int | None = None,
    category_id: int | None = None,
) -> SharedExpense:
    """Correct a Shared Expense — anyone's, by any Account in the Group
    (issue #143): its day, amount, Description, payer and Shares are
    replaced by what is sent, under the rules of entering one. In one
    database transaction every claiming Account's side is brought in line
    (`_sync_side`): the corrector's own Transactions change at once, a
    side still pending changes by itself, a side already Approved is
    proposed a replacement or a removal. `wallet_id` and `category_id` are
    the corrector's own side: needed when the correction makes them the
    payer and they have no paying Wallet to keep. Raises as
    `create_shared_expense` does; on any of them nothing is written."""
    try:
        group_service.lock_group(session, group)
        session.refresh(shared_expense, with_for_update=True)
        if shared_expense.deleted_at is not None:
            raise group_service.NotInGroup()
        members = _members_by_id(session, group)
        shares = _shares_or_raise(
            members, amount, payer_member_id, member_ids, typed_shares
        )
        corrector = next(m for m in members.values() if m.account_id == account_id)
        described_as = shared_expense.description
        shared_expense.date = DateObj.fromisoformat(date)
        shared_expense.amount = amount
        shared_expense.description = description
        shared_expense.payer_member_id = payer_member_id
        shared_expense.changed_by_member_id = corrector.id
        session.execute(
            delete(Share).where(Share.shared_expense_id == shared_expense.id)
        )
        for member_id, share in shares.items():
            session.add(
                Share(
                    shared_expense_id=shared_expense.id,
                    member_id=member_id,
                    amount=share,
                )
            )
        session.flush()
        _sync_every_side(
            session,
            group,
            shared_expense,
            shares,
            members,
            actor_account_id=account_id,
            wallet_id=wallet_id,
            category_id=category_id,
            described_as=described_as,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return shared_expense


def delete_shared_expense(
    session: Session, account_id: int, group: Group, shared_expense: SharedExpense
) -> None:
    """Delete a Shared Expense — anyone's, by any Account in the Group
    (issue #143). The row stays, marked deleted, because an Account that
    Approved it keeps Transactions that came from it until it Approves
    their removal; it is listed for nobody from now on. In one database
    transaction: the deleter's own Transactions for it are removed at once,
    pending Drafts go by themselves, and every other Account that Approved
    is proposed a removal (ADR-0039)."""
    try:
        group_service.lock_group(session, group)
        session.refresh(shared_expense, with_for_update=True)
        if shared_expense.deleted_at is not None:
            raise group_service.NotInGroup()
        members = _members_by_id(session, group)
        deleter = next(m for m in members.values() if m.account_id == account_id)
        shared_expense.deleted_at = datetime.now(timezone.utc)
        shared_expense.changed_by_member_id = deleter.id
        session.flush()
        _sync_every_side(
            session, group, shared_expense, {}, members, actor_account_id=account_id
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


def shared_expenses_of(session: Session, group: Group) -> list[SharedExpenseView]:
    """The Group's Shared Expenses, newest day first, each with its Shares
    in Member order. Deleted ones are not listed."""
    shared_expenses = list(
        session.scalars(
            select(SharedExpense)
            .where(
                SharedExpense.group_id == group.id, SharedExpense.deleted_at.is_(None)
            )
            .order_by(SharedExpense.date.desc(), SharedExpense.id.desc())
        )
    )
    shares: dict[int, list[Share]] = {}
    for share in session.scalars(
        select(Share)
        .join(GroupMember, GroupMember.id == Share.member_id)
        .where(Share.shared_expense_id.in_([row.id for row in shared_expenses]))
        .order_by(GroupMember.position)
    ):
        shares.setdefault(share.shared_expense_id, []).append(share)
    return [
        SharedExpenseView(shared_expense=row, shares=shares.get(row.id, []))
        for row in shared_expenses
    ]


def _members_in_order(session: Session, group: Group) -> list[GroupMember]:
    return list(
        session.scalars(
            select(GroupMember)
            .where(GroupMember.group_id == group.id)
            .order_by(GroupMember.position)
        )
    )


def group_tally(
    session: Session, group: Group, views: list[SharedExpenseView]
) -> list[TallyRow]:
    """The Group Tally (issue #144, ADR-0038): for every pair of Members,
    the earlier in Member order first, what the first paid for the second's
    Shares minus what the second paid for the first's, over `views` — the
    Group's Shared Expenses that are not deleted. Derived on every read and
    never stored. It holds for any payer and any Shares, and for Members
    nobody claimed. It is what the Group generated between the two, not
    what is outstanding: a repayment is a Transfer in a ledger, enters no
    Group, and so never moves it."""
    paid: dict[tuple[int, int], Decimal] = {}
    for view in views:
        payer = view.payer_member_id
        for share in view.shares:
            if share.member_id != payer:
                key = (payer, share.member_id)
                paid[key] = paid.get(key, Decimal("0.00")) + share.amount
    members = _members_in_order(session, group)
    nothing = Decimal("0.00")
    return [
        TallyRow(
            member_id=first.id,
            other_member_id=second.id,
            amount=paid.get((first.id, second.id), nothing)
            - paid.get((second.id, first.id), nothing),
        )
        for index, first in enumerate(members)
        for second in members[index + 1 :]
    ]


def side_states(
    session: Session, group: Group, views: list[SharedExpenseView]
) -> dict[int, dict[int, SideState]]:
    """For each Shared Expense (by id), every Member's side in the Group's
    Member order (issue #144). Derived on every read, never stored: a
    Member nobody claimed is not on the app; an Account with a Draft for
    the Shared Expense is pending — also when it Approved an earlier
    version and a correction waits — and so is one it concerns that has
    neither Draft nor Transactions yet; an Account whose Transactions for
    it stand with nothing waiting has Approved; anyone else is not
    concerned. That word is all another Account's ledger gives away
    (ADR-0037)."""
    members = _members_in_order(session, group)
    ids = [view.shared_expense.id for view in views]
    claimers = [m.account_id for m in members if m.account_id is not None]

    def _sides_with(model: type[DraftTransaction] | type[Transaction]) -> set[tuple[int, int]]:
        """The (Account, Shared Expense) pairs with a row of `model`."""
        if not ids or not claimers:
            return set()
        rows = session.execute(
            select(model.account_id, model.shared_expense_id)
            .where(
                model.shared_expense_id.in_(ids),
                model.account_id.in_(claimers),
            )
            .distinct()
        ).all()
        return {(account_id, shared_expense_id) for account_id, shared_expense_id in rows}

    waiting = _sides_with(DraftTransaction)
    written = _sides_with(Transaction)
    states: dict[int, dict[int, SideState]] = {}
    for view in views:
        shared_expense = view.shared_expense
        concerned = {share.member_id for share in view.shares}
        concerned.add(view.payer_member_id)
        sides: dict[int, SideState] = {}
        for member in members:
            if member.account_id is None:
                state = SideState.UNCLAIMED
            elif (member.account_id, shared_expense.id) in waiting:
                state = SideState.PENDING
            elif (member.account_id, shared_expense.id) in written:
                state = SideState.APPROVED
            elif member.id in concerned:
                state = SideState.PENDING
            else:
                state = SideState.NOT_CONCERNED
            sides[member.id] = state
        states[shared_expense.id] = sides
    return states


def draft_provenance(
    session: Session, drafts: list[DraftTransaction]
) -> dict[int, DraftProvenance]:
    """For each Draft that came from a Shared Expense (by Draft id): the
    Group it belongs to and the name of the Member who entered it — whom to
    talk to, since such a Draft has no Discard (ADR-0039)."""
    by_expense: dict[int, list[DraftTransaction]] = {}
    for draft in drafts:
        if draft.shared_expense_id is not None:
            by_expense.setdefault(draft.shared_expense_id, []).append(draft)
    if not by_expense:
        return {}
    changer = aliased(GroupMember)
    rows = session.execute(
        select(
            SharedExpense.id, Group.id, Group.name, GroupMember.name, changer.name
        )
        .join(Group, Group.id == SharedExpense.group_id)
        .outerjoin(GroupMember, GroupMember.id == SharedExpense.entered_by_member_id)
        .outerjoin(changer, changer.id == SharedExpense.changed_by_member_id)
        .where(SharedExpense.id.in_(by_expense))
    ).all()
    contact_ids = {
        draft.contact_member_id
        for draft in drafts
        if draft.contact_member_id is not None
    }
    contact_names = dict(
        session.execute(
            select(GroupMember.id, GroupMember.name).where(
                GroupMember.id.in_(contact_ids)
            )
        )
        .tuples()
        .all()
    )
    provenance: dict[int, DraftProvenance] = {}
    for shared_expense_id, group_id, group_name, entered_by, changed_by in rows:
        for draft in by_expense[shared_expense_id]:
            provenance[draft.id] = DraftProvenance(
                group_id=group_id,
                group_name=group_name,
                entered_by=entered_by,
                changed_by=changed_by,
                contact_name=(
                    contact_names.get(draft.contact_member_id)
                    if draft.contact_member_id is not None
                    else None
                ),
            )
    return provenance
