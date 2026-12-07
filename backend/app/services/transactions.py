"""Transaction business rules. Called by the HTTP layer; never from tests.

Rules from CONTEXT.md: Expense/Income reference one Wallet of the Account;
Transfers reference Source and Destination Wallets that must differ, never
carry a Category, and never change Net Worth; Cash negativity is allowed but
warned (the indicator is computed at the HTTP layer from the derived Balance);
Contact Wallets move money via Transfers and may be the Wallet of an Expense
(consumption the contact paid for, ADR-0017); Incomes never touch them; a
Category attaches only to Transactions of its Type; Opening Balance
Transactions are created by the Wallet lifecycle and are read-only here. An
Expense may optionally link one Recurring Cost (issue #57) and an Income may Recurring
Income (issue #61), each paying exactly one Occurrence — the oldest Unpaid
one at link time, pinned then and never reassigned; because a Transaction is
one type, the two links can never coexist (at most one link per Transaction);
a Transfer never carries a link (ADR-0010/0011) — except one crossing exactly one own
(non-Contact) Wallet and one Contact Wallet, which may carry the matching-direction link
(ADR-0027): a Transfer whose source is a Contact Wallet may pin a Recurring Income, a
Transfer whose destination is a Contact Wallet may pin a Recurring Cost.

A Recurring link is a row of its own, a `RecurringLink` in the Transaction's
`links` (issue #164, ADR-0041): this module is the only writer of those rows
besides Restore. Still one per Transaction; issue #165 lets it carry several.
"""

from datetime import date as DateObj, datetime
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.dates import from_rome_day
from app.models import (
    Category,
    RecurringCost,
    RecurringIncome,
    RecurringLink,
    Transaction,
    TransactionType,
    Wallet,
    WalletType,
)
from app.services.occurrences import timeline_for
from app.services.recurring import COST, INCOME, Definition, Kind, kind_of
from app.services.rules import RuleError
from app.services.scoping import owned_or_raise


class TransactionRuleError(RuleError):
    """A CONTEXT.md rule rejects the write; maps to 422 with the message.
    Each rule names itself with a code (issue #152): a Shared Expense, a
    bundle Approve or a proposed change can meet any of them, and those
    screens say every refusal from the catalog in the user's Language."""


def _pin_for(
    session: Session,
    definition: Definition,
    *,
    exclude_transaction_id: int | None = None,
) -> DateObj:
    """The Occurrence a new link pays — the definition's oldest Unpaid one
    on its Occurrence Timeline (issues #57 and #61) — stored on the link at
    this moment and never recomputed by later edits. The Transaction's own
    pin is excluded when relinking, so it can re-pin the very Occurrence it
    already covers. A frozen definition's Timeline has nothing to pay
    (ADR-0028): the link is rejected."""
    pin = timeline_for(
        session, definition, exclude_transaction_id=exclude_transaction_id
    ).oldest_unpaid()
    if pin is None:
        raise _frozen_link_error(definition)
    return pin


def _frozen_link_error(definition: Definition) -> TransactionRuleError:
    """The one rule error for a link on a frozen definition (ADR-0028): a
    frozen Recurring Cost or Recurring Income is read-only and generates
    no Occurrence a link could pay."""
    noun = kind_of(definition).noun
    return TransactionRuleError(
        f"A frozen recurring {noun} cannot accept new links",
        code=f"transaction.frozen_recurring_{noun}",
    )


def _check_pin_free(
    session: Session,
    definition: Definition,
    occurrence_date: str | None,
    transaction_id: int,
) -> None:
    """An undo's pin must land on a free Occurrence (ADR-0031): the
    definition accepts links (not frozen, ADR-0028) and no other
    Transaction pins that date — the restored row's own id excluded, in
    case it somehow lingers."""
    if definition.frozen:
        raise _frozen_link_error(definition)
    if occurrence_date is None:
        return
    timeline = timeline_for(session, definition, exclude_transaction_id=transaction_id)
    if timeline.is_paid(DateObj.fromisoformat(occurrence_date)):
        raise TransactionRuleError(
            "This Occurrence was already paid by another Transaction",
            code="transaction.occurrence_paid",
        )


def _link_to(definition: Definition, occurrence_date: DateObj | None) -> RecurringLink:
    """A new Recurring link to the definition, pinned on the Occurrence
    (issue #164). The definition's kind picks the column."""
    return RecurringLink(
        **{kind_of(definition).pin_column.key: definition.id},
        occurrence_date=occurrence_date,
    )


def _set_link(session: Session, transaction: Transaction, definition: Definition) -> None:
    """Link the Transaction to the definition, paying its oldest Unpaid
    Occurrence right now — the Transaction's own pin excluded, so a relink
    can re-pin the very Occurrence it already covers. The assignment is
    pinned at this moment: a later date edit never reassigns it (issues
    #57 and #61). A Transaction carries one link, so a relink rewrites its
    row in place: replacing the row would insert the new pin before the
    old one is deleted, and trip the one-payer-per-Occurrence index when
    the two are the same Occurrence."""
    pin = _pin_for(session, definition, exclude_transaction_id=transaction.id)
    link = transaction.link
    if link is None:
        transaction.links.append(_link_to(definition, pin))
        return
    kind = kind_of(definition)
    link.recurring_cost_id = definition.id if kind is COST else None
    link.recurring_income_id = definition.id if kind is INCOME else None
    link.occurrence_date = pin


def _unlink(transaction: Transaction, kind: Kind) -> None:
    """Remove the Transaction's link of `kind`, if it has one: the row is
    deleted, which frees its Occurrence. A link of the other kind is left
    alone."""
    transaction.links[:] = [
        link for link in transaction.links if getattr(link, kind.pin_column.key) is None
    ]


def ensure_wallet_writable(wallet: Wallet) -> None:
    """Raise when the Wallet is frozen (ADR-0002): no new Transactions can be
    created on it and its existing Transactions can neither be edited nor
    deleted. The Shared Expense form checks its locked Wallets with it too
    (issue #153)."""
    if wallet.frozen:
        raise TransactionRuleError("Frozen Wallets are read-only", code="wallet.frozen")


def _locked_wallet(session: Session, wallet_id: int) -> Wallet:
    """The Wallet row locked FOR UPDATE, so that writes on it serialize with a
    concurrent freeze (whose Balance check must not see a stale sum)."""
    wallet = session.scalar(
        select(Wallet).where(Wallet.id == wallet_id).with_for_update()
    )
    # A Transaction's Wallet always exists: wallets are never hard-deleted
    # (ADR-0002), and every write validates ownership first.
    assert wallet is not None
    return wallet


def lock_wallets(session: Session, *wallet_ids: int) -> dict[int, Wallet]:
    """The given Wallet rows, each locked FOR UPDATE once. Locks are taken in
    ascending id order so two concurrent Transfers in opposite directions lock
    the same order and cannot deadlock — and so a caller that writes several
    Transactions in one database transaction (the Shared Expense form, issue
    #153) can lock every Wallet they touch up front, in the one order."""
    return {
        wallet_id: _locked_wallet(session, wallet_id) for wallet_id in sorted(set(wallet_ids))
    }


def _transfer_legs(transaction: Transaction) -> tuple[int, int]:
    """The Source and Destination Wallet ids of a Transfer row (both are always
    set by `create_transaction`)."""
    if transaction.source_wallet_id is None or transaction.destination_wallet_id is None:
        raise TransactionRuleError(
            "Transfers need source and destination Wallets",
            code="transaction.transfer_wallets",
        )
    return transaction.source_wallet_id, transaction.destination_wallet_id


def _ensure_transaction_wallets_writable(
    session: Session, transaction: Transaction
) -> None:
    """Lock the Wallet(s) a write touches and raise when any is frozen
    (ADR-0002). A Transfer locks both legs in ascending id order; anything else
    locks its single Wallet. The lock also serializes the write against a
    concurrent freeze (whose Balance check must not see a stale sum)."""
    if transaction.type == TransactionType.TRANSFER.value:
        wallets = lock_wallets(session, *_transfer_legs(transaction))
    else:
        assert transaction.wallet_id is not None  # Expense/Income always have one
        wallets = {transaction.wallet_id: _locked_wallet(session, transaction.wallet_id)}
    for wallet in wallets.values():
        ensure_wallet_writable(wallet)


def _transfer_leg_wallets(
    session: Session, transaction: Transaction
) -> tuple[Wallet, Wallet]:
    """The Source and Destination Wallet rows of a Transfer row. Wallets are
    never hard-deleted (ADR-0002) and every write validates ownership first,
    so both always exist."""
    source_id, destination_id = _transfer_legs(transaction)
    source = session.get(Wallet, source_id)
    destination = session.get(Wallet, destination_id)
    assert source is not None and destination is not None
    return source, destination


def _check_transfer_cost_link_legs(source: Wallet, destination: Wallet) -> None:
    """ADR-0027: a Transfer may carry a Recurring Cost link only when its
    destination is a Contact Wallet and its source is a non-Contact Wallet —
    money leaving the user's own Wallet for a tracked person, the mirror of a
    linked Expense. Own-to-own and Contact-to-Contact Transfers never
    qualify. The error names the failing condition: a link on a pair that
    does not qualify is rejected, never silently severed."""
    if destination.type != WalletType.CONTACT.value:
        raise TransactionRuleError(
            "A Transfer may carry a Recurring Cost link only when its "
            "destination is a Contact Wallet",
            code="transaction.cost_link_destination",
        )
    if source.type == WalletType.CONTACT.value:
        raise TransactionRuleError(
            "Transfers between two Contact Wallets never carry a recurring link",
            code="transaction.contact_to_contact_link",
        )


def _check_transfer_income_link_legs(source: Wallet, destination: Wallet) -> None:
    """ADR-0027 mirror: a Transfer may carry a Recurring Income link only
    when its source is a Contact Wallet and its destination is a non-Contact
    Wallet — money arriving from a tracked person, the mirror of a linked
    Income. Own-to-own and Contact-to-Contact Transfers never qualify; the
    error names the failing condition."""
    if source.type != WalletType.CONTACT.value:
        raise TransactionRuleError(
            "A Transfer may carry a Recurring Income link only when its "
            "source is a Contact Wallet",
            code="transaction.income_link_source",
        )
    if destination.type == WalletType.CONTACT.value:
        raise TransactionRuleError(
            "Transfers between two Contact Wallets never carry a recurring link",
            code="transaction.contact_to_contact_link",
        )


def _check_category_matches(session: Session, account_id: int, category_id: int, type: str) -> None:
    category = owned_or_raise(session, Category, account_id, category_id)
    if category.type != type:
        raise TransactionRuleError(
            "A Category attaches only to Transactions of its Type",
            code="transaction.category_type",
        )


def _check_create_rules(
    session: Session,
    account_id: int,
    *,
    type: str,
    wallet_id: int | None,
    source_wallet_id: int | None,
    destination_wallet_id: int | None,
    category_id: int | None,
    recurring_cost_id: int | None = None,
    recurring_income_id: int | None = None,
) -> tuple[Wallet, ...]:
    """Every CONTEXT.md rule a create must satisfy, without locking or
    inserting. Returns the Wallets the create touches (the caller locks them
    before writing). `create_transaction` and the import pipeline's preview
    judge a create through this one set of rules, so a typed Transaction and
    an imported row cannot drift (T13 follow-up). The freeze rule is checked
    here (lock-free) and again under the lock in `create_transaction`, which
    is what serializes the write against a concurrent freeze."""
    if type not in (
        TransactionType.EXPENSE.value,
        TransactionType.INCOME.value,
        TransactionType.TRANSFER.value,
    ):
        raise TransactionRuleError(
            "Type must be expense, income, or transfer", code="transaction.type"
        )
    if type == TransactionType.TRANSFER.value:
        if wallet_id is not None or category_id is not None:
            raise TransactionRuleError(
                "Transfers use source and destination Wallets and never carry "
                "a Category",
                code="transaction.transfer_fields",
            )
        if source_wallet_id is None or destination_wallet_id is None:
            raise TransactionRuleError(
                "Transfers need source and destination Wallets",
                code="transaction.transfer_wallets",
            )
        source = owned_or_raise(session, Wallet, account_id, source_wallet_id)
        destination = owned_or_raise(session, Wallet, account_id, destination_wallet_id)
        if source.id == destination.id:
            raise TransactionRuleError(
                "Source and Destination must be different Wallets",
                code="transaction.same_wallets",
            )
        for wallet in (source, destination):
            ensure_wallet_writable(wallet)
        # The pair-and-direction rule (ADR-0027): a Transfer may carry a link
        # only when its legs are exactly one own Wallet and one Contact
        # Wallet, and the direction picks the kind — source = Contact Wallet
        # links a Recurring Income, destination = Contact Wallet links a
        # Recurring Cost. The two checks are mutually exclusive, so at most
        # one link ever rides a Transfer.
        if recurring_cost_id is not None:
            _check_transfer_cost_link_legs(source, destination)
            # Foreign or absent data is indistinguishable: owned_or_raise
            # raises NotOwned, mapped to 403 by the HTTP layer (ADR-0003).
            cost = owned_or_raise(
                session, RecurringCost, account_id, recurring_cost_id
            )
            if cost.frozen:
                raise _frozen_link_error(cost)
        if recurring_income_id is not None:
            _check_transfer_income_link_legs(source, destination)
            income = owned_or_raise(
                session, RecurringIncome, account_id, recurring_income_id
            )
            if income.frozen:
                raise _frozen_link_error(income)
        return source, destination
    if wallet_id is None:
        raise TransactionRuleError(
            "wallet_id is required for Expense and Income",
            code="transaction.wallet_required",
        )
    if source_wallet_id is not None or destination_wallet_id is not None:
        raise TransactionRuleError(
            "source and destination Wallets are only for Transfers",
            code="transaction.wallets_transfer_only",
        )
    wallet = owned_or_raise(session, Wallet, account_id, wallet_id)
    ensure_wallet_writable(wallet)
    # ADR-0017: an Expense on a Contact Wallet records consumption the
    # contact paid for (the Balance moves toward zero or negative); Incomes
    # never touch Contact Wallets — money coming in from a contact is a
    # Transfer, and a gift is an Income on the user's own Wallet.
    if (
        wallet.type == WalletType.CONTACT.value
        and type != TransactionType.EXPENSE.value
    ):
        raise TransactionRuleError(
            "Incomes can't be recorded on Contact Wallets",
            code="transaction.income_on_contact",
        )
    if category_id is not None:
        _check_category_matches(session, account_id, category_id, type)
    if recurring_cost_id is not None:
        if type != TransactionType.EXPENSE.value:
            raise TransactionRuleError(
                "Only Expenses can be linked to a Recurring Cost",
                code="transaction.cost_link_expense_only",
            )
        # Foreign or absent data is indistinguishable: owned_or_raise raises
        # NotOwned, mapped to 403 by the HTTP layer (ADR-0003).
        cost = owned_or_raise(
            session, RecurringCost, account_id, recurring_cost_id
        )
        if cost.frozen:
            raise _frozen_link_error(cost)
    if recurring_income_id is not None:
        if type != TransactionType.INCOME.value:
            raise TransactionRuleError(
                "Only Incomes can be linked to a Recurring Income",
                code="transaction.income_link_income_only",
            )
        # Foreign or absent data is indistinguishable: owned_or_raise raises
        # NotOwned, mapped to 403 by the HTTP layer (ADR-0003).
        income = owned_or_raise(
            session, RecurringIncome, account_id, recurring_income_id
        )
        if income.frozen:
            raise _frozen_link_error(income)
    return (wallet,)


def validate_create(
    session: Session,
    account_id: int,
    *,
    type: str,
    wallet_id: int | None = None,
    source_wallet_id: int | None = None,
    destination_wallet_id: int | None = None,
    category_id: int | None = None,
    recurring_cost_id: int | None = None,
    recurring_income_id: int | None = None,
) -> None:
    """Run every rule a create must satisfy, writing nothing. The import
    pipeline's preview validates rows through this so they are judged by the
    same rules as a typed Transaction; `create_transaction` runs the same
    checks and then locks and inserts. Imports never pass a recurring link
    (issues #57/#61: imported rows stay ordinary Transactions)."""
    _check_create_rules(
        session,
        account_id,
        type=type,
        wallet_id=wallet_id,
        source_wallet_id=source_wallet_id,
        destination_wallet_id=destination_wallet_id,
        category_id=category_id,
        recurring_cost_id=recurring_cost_id,
        recurring_income_id=recurring_income_id,
    )


def create_transaction(
    session: Session,
    account_id: int,
    *,
    type: str,
    amount: Decimal,
    date: str,
    wallet_id: int | None = None,
    source_wallet_id: int | None = None,
    destination_wallet_id: int | None = None,
    category_id: int | None = None,
    recurring_cost_id: int | None = None,
    recurring_income_id: int | None = None,
    description: str | None = None,
    latitude: Decimal | None = None,
    longitude: Decimal | None = None,
    place_name: str | None = None,
    place_id: str | None = None,
    commit: bool = True,
) -> Transaction:
    # The rules are checked here (and by the import preview, through
    # validate_create) before any lock or insert: one set of rules for every
    # create path.
    wallets = _check_create_rules(
        session,
        account_id,
        type=type,
        wallet_id=wallet_id,
        source_wallet_id=source_wallet_id,
        destination_wallet_id=destination_wallet_id,
        category_id=category_id,
        recurring_cost_id=recurring_cost_id,
        recurring_income_id=recurring_income_id,
    )
    # The link pays the oldest Unpaid Occurrence at link time (issues #57
    # and #61) — on a Transfer too, when its pair and direction qualify
    # (ADR-0027). The pin is stored on the link — never recomputed by later
    # edits — and the partial unique indexes on the links (definition,
    # Occurrence date, one per kind) guard the "one payer per Occurrence"
    # invariant against a concurrent double-link race.
    link: RecurringLink | None = None
    if recurring_cost_id is not None:
        cost = session.get(RecurringCost, recurring_cost_id)
        assert cost is not None  # _check_create_rules just validated ownership
        link = _link_to(cost, _pin_for(session, cost))
    elif recurring_income_id is not None:
        income = session.get(RecurringIncome, recurring_income_id)
        assert income is not None  # _check_create_rules just validated ownership
        link = _link_to(income, _pin_for(session, income))
    # Lock the touched Wallets in ascending id order and enforce the freeze
    # rule under the lock, so the write serializes with a concurrent freeze
    # (whose Balance check must not see a stale sum).
    locked = lock_wallets(session, *(wallet.id for wallet in wallets))
    for wallet in locked.values():
        ensure_wallet_writable(wallet)
    if type == TransactionType.TRANSFER.value:
        transaction = Transaction(
            account_id=account_id,
            type=type,
            amount=amount,
            date=from_rome_day(date),
            source_wallet_id=source_wallet_id,
            destination_wallet_id=destination_wallet_id,
            description=description,
            latitude=latitude,
            longitude=longitude,
            place_name=place_name,
            place_id=place_id,
        )
    else:
        transaction = Transaction(
            account_id=account_id,
            wallet_id=wallet_id,
            type=type,
            amount=amount,
            date=from_rome_day(date),
            category_id=category_id,
            description=description,
            latitude=latitude,
            longitude=longitude,
            place_name=place_name,
            place_id=place_id,
        )
    if link is not None:
        # A qualifying Transfer carries its link and pin exactly like an
        # Expense or Income does (ADR-0027).
        transaction.links.append(link)
    session.add(transaction)
    if commit:
        # The import pipeline (T13) calls this with commit=False to insert many
        # rows in one transaction; the caller commits once (or rolls back).
        session.commit()
        session.refresh(transaction)
    return transaction


def update_transaction(
    session: Session,
    account_id: int,
    transaction: Transaction,
    *,
    changes: dict,
    commit: bool = True,
) -> Transaction:
    """Apply the provided changes. `changes` comes from the schema's
    `model_dump(exclude_unset=True)`: a field present in the payload is applied
    even when its value is null (clearing the optional field); a field absent
    from the payload is untouched. With `commit=False` the caller commits: an
    edit carried to the other side of a mirror, or the Approve of a
    replacement, is one database transaction (issue #158)."""
    if transaction.type == TransactionType.OPENING_BALANCE.value:
        raise TransactionRuleError(
            "Opening Balance Transactions are read-only",
            code="transaction.opening_balance",
        )

    _ensure_transaction_wallets_writable(session, transaction)

    if transaction.type == TransactionType.TRANSFER.value:
        if "category_id" in changes:
            raise TransactionRuleError(
                "Transfers never carry a Category", code="transaction.transfer_category"
            )
    elif "category_id" in changes:
        category_id = changes["category_id"]
        if category_id is not None:
            _check_category_matches(
                session, account_id, category_id, transaction.type
            )
        transaction.category_id = category_id
    if "recurring_cost_id" in changes:
        recurring_cost_id = changes["recurring_cost_id"]
        if transaction.type == TransactionType.TRANSFER.value:
            # ADR-0027: a Transfer may carry the Recurring Cost link only
            # when its pair qualifies — destination a Contact Wallet, source
            # not. Unlinking is always allowed (the user unlinks in the same
            # edit and it succeeds); a link-set on a pair that does not
            # qualify is rejected, never silently severed. The legs are
            # immutable on edit, so the stored legs are the pair the write
            # leaves in place.
            if recurring_cost_id is None:
                # Unlinking frees the Occurrence; an income link, if the
                # Transfer carries that one, is left alone.
                _unlink(transaction, COST)
            else:
                source, destination = _transfer_leg_wallets(session, transaction)
                _check_transfer_cost_link_legs(source, destination)
                cost = owned_or_raise(
                    session, RecurringCost, account_id, recurring_cost_id
                )
                _set_link(session, transaction, cost)
        elif transaction.type != TransactionType.EXPENSE.value:
            raise TransactionRuleError(
                "Only Expenses can be linked to a Recurring Cost",
                code="transaction.cost_link_expense_only",
            )
        elif recurring_cost_id is None:
            # Unlinking frees the Occurrence: the link is removed.
            _unlink(transaction, COST)
        else:
            cost = owned_or_raise(session, RecurringCost, account_id, recurring_cost_id)
            _set_link(session, transaction, cost)
    if "recurring_income_id" in changes:
        recurring_income_id = changes["recurring_income_id"]
        if transaction.type == TransactionType.TRANSFER.value:
            # ADR-0027 mirror: a Transfer may carry the Recurring Income link
            # only when its pair qualifies — source a Contact Wallet,
            # destination not. Same edit contract as the cost link above:
            # unlinking always succeeds, a link-set on a pair that does not
            # qualify is rejected.
            if recurring_income_id is None:
                # Unlinking frees the Occurrence; a cost link is left
                # alone, as in the cost branch above.
                _unlink(transaction, INCOME)
            else:
                source, destination = _transfer_leg_wallets(session, transaction)
                _check_transfer_income_link_legs(source, destination)
                income = owned_or_raise(
                    session, RecurringIncome, account_id, recurring_income_id
                )
                _set_link(session, transaction, income)
        elif transaction.type != TransactionType.INCOME.value:
            raise TransactionRuleError(
                "Only Incomes can be linked to a Recurring Income",
                code="transaction.income_link_income_only",
            )
        elif recurring_income_id is None:
            # Unlinking frees the Occurrence: the link is removed.
            _unlink(transaction, INCOME)
        else:
            income = owned_or_raise(
                session, RecurringIncome, account_id, recurring_income_id
            )
            _set_link(session, transaction, income)
    if "amount" in changes:
        transaction.amount = changes["amount"]
    if "date" in changes:
        transaction.date = from_rome_day(changes["date"])
    if "description" in changes:
        transaction.description = changes["description"]
    if "latitude" in changes or "longitude" in changes:
        latitude, longitude = changes.get("latitude"), changes.get("longitude")
        if (latitude is None) != (longitude is None):
            raise TransactionRuleError(
                "latitude and longitude must be set together",
                code="transaction.coordinates",
            )
        transaction.latitude = latitude
        transaction.longitude = longitude
    # The Place reference follows the same contract: a field present in the
    # payload is applied even when null (clearing it); a field absent is
    # untouched, so a coordinates-only PATCH never disturbs a stored Place
    # (ADR-0005).
    if "place_name" in changes:
        transaction.place_name = changes["place_name"]
    if "place_id" in changes:
        transaction.place_id = changes["place_id"]

    if commit:
        session.commit()
        session.refresh(transaction)
    return transaction


def delete_transaction(
    session: Session, transaction: Transaction, *, commit: bool = True
) -> None:
    """Delete a Transaction under the frozen-Wallet rule. With `commit=False`
    the caller commits: a deletion carried to the other side of a mirror, or
    the Approve of a removal, is one database transaction (issue #158)."""
    if transaction.type == TransactionType.OPENING_BALANCE.value:
        raise TransactionRuleError(
            "Opening Balance Transactions are read-only",
            code="transaction.opening_balance",
        )
    _ensure_transaction_wallets_writable(session, transaction)
    session.delete(transaction)
    if commit:
        session.commit()


def undo_transaction(
    session: Session,
    account_id: int,
    *,
    transaction_id: int,
    type: str,
    amount: Decimal,
    date: str,
    wallet_id: int | None = None,
    source_wallet_id: int | None = None,
    destination_wallet_id: int | None = None,
    category_id: int | None = None,
    recurring_cost_id: int | None = None,
    recurring_income_id: int | None = None,
    occurrence_date: str | None = None,
    description: str | None = None,
    latitude: Decimal | None = None,
    longitude: Decimal | None = None,
    place_name: str | None = None,
    place_id: str | None = None,
    is_share: bool = False,
    commit: bool = True,
) -> Transaction:
    """Re-insert a deleted Transaction with its original id (ADR-0031).
    With `commit=False` the caller commits (issue #158: the undo of a
    mirrored Transaction also restores its pair or its pending mirror).

    `is_share` is the mark of a Transfer the Shared Expense form wrote
    (issue #153): the client sends it back as it got it, so the Transfer
    comes back still a Share for mirroring. Only a Transfer carries it.

    Steps:
    1. Validate ownership of referenced entities (Wallet, Category,
       Recurring Cost/Income).
    2. Check that the target id is not already taken.
    3. If carrying a recurring pin, verify the pinned Occurrence is still
       unpaid (not paid by another Transaction).
    4. Lock the touched Wallets, re-insert with the original id via raw SQL,
       and re-sync the Postgres sequence so future auto_ids never collide.

    Raises NotOwned (→ 403) for missing or foreign entities.
    Raises TransactionRuleError (→ 422) for pin-taken or id-collision.
    """
    # Resolve and validate Wallet(s)
    if type == TransactionType.TRANSFER.value:
        if source_wallet_id is None or destination_wallet_id is None:
            raise TransactionRuleError(
                "Transfers need source and destination Wallets",
                code="transaction.transfer_wallets",
            )
        source = owned_or_raise(session, Wallet, account_id, source_wallet_id)
        destination = owned_or_raise(session, Wallet, account_id, destination_wallet_id)
        if source.id == destination.id:
            raise TransactionRuleError(
                "Source and Destination must be different Wallets",
                code="transaction.same_wallets",
            )
        for w in (source, destination):
            ensure_wallet_writable(w)
        wallet_ids = sorted([source.id, destination.id])
    else:
        if wallet_id is None:
            raise TransactionRuleError(
                "wallet_id is required for Expense and Income",
                code="transaction.wallet_required",
            )
        if is_share:
            raise TransactionRuleError(
                "Only a Transfer can be a Share", code="transaction.share_transfer_only"
            )
        wallet = owned_or_raise(session, Wallet, account_id, wallet_id)
        ensure_wallet_writable(wallet)
        wallet_ids = [wallet.id]

    if category_id is not None:
        owned_or_raise(session, Category, account_id, category_id)

    # The original pin comes back exactly (ADR-0031): the pinned Occurrence
    # must still be free on the definition's Timeline, or the undo fails
    # with an explicit message rather than re-linking elsewhere.
    linked: list[Definition] = []
    if recurring_cost_id is not None:
        linked.append(owned_or_raise(session, RecurringCost, account_id, recurring_cost_id))
    if recurring_income_id is not None:
        linked.append(
            owned_or_raise(session, RecurringIncome, account_id, recurring_income_id)
        )
    for definition in linked:
        _check_pin_free(session, definition, occurrence_date, transaction_id)

    # Lock wallets in ascending id order
    lock_wallets(session, *wallet_ids)

    # Check id not already taken
    if session.get(Transaction, transaction_id) is not None:
        raise TransactionRuleError(
            "Transaction id already exists", code="transaction.id_taken"
        )

    # Re-insert with explicit id via raw SQL
    rome_dt = from_rome_day(date)
    occurrence_dt: DateObj | None = DateObj.fromisoformat(occurrence_date) if occurrence_date else None

    if type == TransactionType.TRANSFER.value:
        session.execute(
            text(
                """INSERT INTO transactions (
                    id, account_id, type, amount, date,
                    source_wallet_id, destination_wallet_id,
                    category_id, description,
                    latitude, longitude, place_name, place_id,
                    is_share, created_at
                ) VALUES (
                    :id, :account_id, :type, :amount, :date,
                    :source_wallet_id, :destination_wallet_id,
                    :category_id, :description,
                    :latitude, :longitude, :place_name, :place_id,
                    :is_share, NOW()
                )"""
            ),
            {
                "id": transaction_id,
                "account_id": account_id,
                "type": type,
                "amount": amount,
                "date": rome_dt,
                "source_wallet_id": source_wallet_id,
                "destination_wallet_id": destination_wallet_id,
                "is_share": is_share,
                "category_id": category_id,
                "description": description,
                "latitude": latitude,
                "longitude": longitude,
                "place_name": place_name,
                "place_id": place_id,
            },
        )
    else:
        session.execute(
            text(
                """INSERT INTO transactions (
                    id, account_id, type, amount, date,
                    wallet_id, category_id, description,
                    latitude, longitude, place_name, place_id,
                    created_at
                ) VALUES (
                    :id, :account_id, :type, :amount, :date,
                    :wallet_id, :category_id, :description,
                    :latitude, :longitude, :place_name, :place_id,
                    NOW()
                )"""
            ),
            {
                "id": transaction_id,
                "account_id": account_id,
                "type": type,
                "amount": amount,
                "date": rome_dt,
                "wallet_id": wallet_id,
                "category_id": category_id,
                "description": description,
                "latitude": latitude,
                "longitude": longitude,
                "place_name": place_name,
                "place_id": place_id,
            },
        )

    # The links come back as new rows on the original pin (issue #164): a
    # link has no identity a client holds, so only its definition and
    # Occurrence are replayed. Flushed here so the re-read below finds them.
    for definition in linked:
        link = _link_to(definition, occurrence_dt)
        link.transaction_id = transaction_id
        session.add(link)
    session.flush()

    # Re-sync the sequence: set to max(id) so future auto-generated ids
    # never collide with the restored id
    session.execute(
        text(
            "SELECT setval(pg_get_serial_sequence('transactions', 'id'), "
            "COALESCE((SELECT MAX(id) FROM transactions), 1))"
        )
    )

    if commit:
        session.commit()

    restored = session.get(Transaction, transaction_id)
    assert restored is not None
    return restored
