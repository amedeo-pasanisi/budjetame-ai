"""Transaction business rules. Called by the HTTP layer; never from tests.

Rules from CONTEXT.md: Expense/Income reference one Wallet of the Account;
Transfers reference Source and Destination Wallets that must differ, never
carry a Category, and never change Net Worth; Cash negativity is allowed but
warned (the indicator is computed at the HTTP layer from the derived Balance);
Contact Wallets move money via Transfers and may be the Wallet of an Expense
(consumption the contact paid for, ADR-0017); Incomes never touch them; a
Category attaches only to Transactions of its Type; Opening Balance
Transactions are created by the Wallet lifecycle and are read-only here.

Recurring links (ADR-0041, issue #165). A Transaction may carry several
Recurring links, each paying exactly one Occurrence — a row of its own, a
`RecurringLink` in the Transaction's `links` (issue #164); this module is
the only writer of those rows besides Restore. All the links of one
Transaction are one kind, picked by its type and, for a Transfer, its
direction (ADR-0027): an Expense, or a Transfer from an own Wallet to a
Contact Wallet, pays Recurring Costs; an Income, or a Transfer from a
Contact Wallet to an own one, Recurring Incomes; any other Transfer carries
no link. A write names the complete list of links the Transaction should
end with (`LinkRequest`): an existing link by its id — its pin is kept — or
a new one by its definition, which then pays that definition's oldest
Unpaid, un-Skipped Occurrence, in list order. The links a write drops are
freed before its new ones resolve. The write is atomic: one link that
cannot be made refuses it whole, and nothing is ever severed silently.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date as DateObj, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.dates import from_rome_day
from app.models import (
    Category,
    RecurringLink,
    Transaction,
    TransactionType,
    Wallet,
    WalletType,
)
from app.services import recurring as recurring_service
from app.services.occurrences import Timeline, timeline_for
from app.services.recurring import COST, INCOME, Definition, Kind, kind_of
from app.services.rules import RuleError
from app.services.scoping import NotOwned, owned_or_raise


class TransactionRuleError(RuleError):
    """A CONTEXT.md rule rejects the write; maps to 422 with the message.
    Each rule names itself with a code (issue #152): a Shared Expense, a
    bundle Approve or a proposed change can meet any of them, and those
    screens say every refusal from the catalog in the user's Language."""


# The kinds by the name the wire and the Backup give them.
_KINDS: dict[str, Kind] = {COST.noun: COST, INCOME.noun: INCOME}


@dataclass(frozen=True)
class LinkRequest:
    """One entry of the list of links a write wants the Transaction to end
    with (ADR-0041): an existing link, named by `link_id` — it keeps its
    pin — or a new one, named by `definition_id`, which is resolved. On the
    wire the kind is never sent: it follows from the Transaction. `kind` is
    for the callers that hold a definition id of a stated kind — the
    definitions a Draft Transaction lists (issue #167) — so that a Recurring
    Cost on money coming in is refused by the kind rule rather than looked
    up as a Recurring Income."""

    link_id: int | None = None
    definition_id: int | None = None
    kind: Kind | None = None


def link_requests(
    entries: Iterable[LinkRequest | Mapping[str, Any]] | None,
) -> list[LinkRequest]:
    """The entries of a write as `LinkRequest`s: the HTTP layer hands the
    schema's dumped entries, the other services build them. No list at all
    is no links."""
    return [
        entry
        if isinstance(entry, LinkRequest)
        else LinkRequest(
            link_id=entry.get("link_id"), definition_id=entry.get("definition_id")
        )
        for entry in entries or ()
    ]


class LinkDefinitionNotFound(NotOwned, RuleError):
    """The definition a new link names is another Account's, or does not
    exist. It is `NotOwned`: every caller answers it as it answers any
    foreign row, a 403 that tells the two apart no more than before
    (ADR-0003). It is also a rule that names itself, because a write
    refused for one of its links says so in the user's Language, at the
    links (ADR-0041): the 403 carries the code (`app.rule_errors.not_owned`)."""

    def __init__(self, kind: Kind) -> None:
        RuleError.__init__(
            self,
            f"{kind.label} not found",
            code=f"transaction.recurring_{kind.noun}_not_found",
        )


def _owned_definition(
    session: Session, kind: Kind, account_id: int, definition_id: int
) -> Definition:
    """The Account's definition of `kind` a link names, or
    `LinkDefinitionNotFound`."""
    try:
        return recurring_service.owned(session, kind, account_id, definition_id)
    except NotOwned:
        raise LinkDefinitionNotFound(kind) from None


# A refusal about one link says which (issue #163, story 24): the rules
# below carry the definition's `name` — and the Occurrence's `date`, an ISO
# day, where one is at stake — as the params the catalogs put in the
# sentence. A definition is only ever named to the Account that owns it.


def _frozen_link_error(definition: Definition) -> TransactionRuleError:
    """The one rule error for a link on a frozen definition (ADR-0028): a
    frozen Recurring Cost or Recurring Income is read-only and generates
    no Occurrence a link could pay."""
    noun = kind_of(definition).noun
    return TransactionRuleError(
        f'The recurring {noun} "{definition.name}" is frozen: a frozen '
        f"recurring {noun} cannot accept new links",
        code=f"transaction.frozen_recurring_{noun}",
        name=definition.name,
    )


def _check_pin_free(
    session: Session, definition: Definition, occurrence_date: str | None
) -> None:
    """An undo's pin must land on a free Occurrence (ADR-0031): the
    definition accepts links (not frozen, ADR-0028) and no Transaction pins
    that date."""
    if definition.frozen:
        raise _frozen_link_error(definition)
    if occurrence_date is None:
        return
    if timeline_for(session, definition).is_paid(DateObj.fromisoformat(occurrence_date)):
        raise TransactionRuleError(
            f"The Occurrence of {occurrence_date} of the recurring "
            f'{kind_of(definition).noun} "{definition.name}" was already paid '
            "by another Transaction",
            code="transaction.occurrence_paid",
            name=definition.name,
            date=occurrence_date,
        )


def _link_to(definition: Definition, occurrence_date: DateObj | None) -> RecurringLink:
    """A new Recurring link to the definition, pinned on the Occurrence
    (issue #164). The definition's kind picks the column."""
    return RecurringLink(
        **{kind_of(definition).pin_column.key: definition.id},
        occurrence_date=occurrence_date,
    )


def _is_contact(wallet: Wallet) -> bool:
    return wallet.type == WalletType.CONTACT.value


def linkable_kinds(
    type: str | None,
    *,
    source_is_contact: bool | None = None,
    destination_is_contact: bool | None = None,
) -> frozenset[Kind]:
    """The kinds of Recurring link a Transaction may carry (ADR-0027/0041),
    as far as what is known of it tells — the one statement of the rule,
    for the ledger's writes, Restore and the Assistant's Drafts. The type
    picks the kind and, for a Transfer, the direction: money going out to
    a Contact Wallet pays Recurring Costs, money coming in from one
    Recurring Incomes. None stands for what is not known yet — a Draft's
    missing type, or a leg it does not name — and rules nothing out. A
    Transaction known whole has one kind, or none: a Transfer whose pair
    is not exactly one own Wallet and one Contact Wallet, an Opening
    Balance."""
    if type is None:
        return frozenset((COST, INCOME))
    if type == TransactionType.EXPENSE.value:
        return frozenset((COST,))
    if type == TransactionType.INCOME.value:
        return frozenset((INCOME,))
    if type != TransactionType.TRANSFER.value:
        return frozenset()
    kinds = set()
    if source_is_contact is not True and destination_is_contact is not False:
        kinds.add(COST)
    if source_is_contact is not False and destination_is_contact is not True:
        kinds.add(INCOME)
    return frozenset(kinds)


def _fitting_kind(type: str, wallets: Sequence[Wallet]) -> Kind | None:
    """The kind every link of a Transaction must have (`linkable_kinds`),
    or None for a Transaction that carries no link. `wallets` is the
    Wallet of an Expense or Income, or a Transfer's Source and
    Destination."""
    if type == TransactionType.TRANSFER.value:
        source, destination = wallets
        kinds = linkable_kinds(
            type,
            source_is_contact=_is_contact(source),
            destination_is_contact=_is_contact(destination),
        )
    else:
        kinds = linkable_kinds(type)
    return next(iter(kinds), None)


def _refuse_kind(
    definition: Definition | None, type: str, wallets: Sequence[Wallet]
) -> TransactionRuleError:
    """The rule error for a link of a kind the Transaction cannot carry —
    `definition` when the link's definition is known, and then the error
    names it; None when all that is known is that this Transfer carries no
    link, whatever the link names. The error names the failing condition:
    a link is refused, never silently dropped (ADR-0027)."""
    if type == TransactionType.TRANSFER.value:
        source, destination = wallets
        if _is_contact(source) and _is_contact(destination):
            return TransactionRuleError(
                "Transfers between two Contact Wallets never carry a recurring link",
                code="transaction.contact_to_contact_link",
            )
        if definition is None:
            return TransactionRuleError(
                "A Transfer carries Recurring links only between one of your own "
                "Wallets and a Contact Wallet",
                code="transaction.link_transfer_pair",
            )
        if kind_of(definition) is COST:
            return TransactionRuleError(
                f'"{definition.name}" is a Recurring Cost: a Transfer may carry '
                "a Recurring Cost link only when its destination is a Contact Wallet",
                code="transaction.cost_link_destination",
                name=definition.name,
            )
        return TransactionRuleError(
            f'"{definition.name}" is a Recurring Income: a Transfer may carry '
            "a Recurring Income link only when its source is a Contact Wallet",
            code="transaction.income_link_source",
            name=definition.name,
        )
    # An Expense or an Income has a kind of its own, so the link refused
    # is always one whose definition was found.
    assert definition is not None
    if kind_of(definition) is COST:
        return TransactionRuleError(
            f'"{definition.name}" is a Recurring Cost: only Expenses can be '
            "linked to a Recurring Cost",
            code="transaction.cost_link_expense_only",
            name=definition.name,
        )
    return TransactionRuleError(
        f'"{definition.name}" is a Recurring Income: only Incomes can be '
        "linked to a Recurring Income",
        code="transaction.income_link_income_only",
        name=definition.name,
    )


def _definition_for(
    session: Session,
    account_id: int,
    request: LinkRequest,
    type: str,
    wallets: Sequence[Wallet],
) -> Definition:
    """The definition a new link names, under every rule a link must pass:
    it is of the Transaction's kind, the Account's own, and not frozen
    (ADR-0028). An id sent without a kind is read as one of the fitting
    kind; when the Account has no such definition but has one of the other
    kind under that id, the kind rule says so, by name. Foreign or absent
    raises `LinkDefinitionNotFound` (403, ADR-0003) — before the kind rule,
    which names the definition and so only ever judges the Account's own."""
    assert request.definition_id is not None
    fitting = _fitting_kind(type, wallets)
    if request.kind is not None:
        definition = _owned_definition(
            session, request.kind, account_id, request.definition_id
        )
        if request.kind is not fitting:
            raise _refuse_kind(definition, type, wallets)
    elif fitting is None:
        raise _refuse_kind(None, type, wallets)
    else:
        try:
            definition = _owned_definition(
                session, fitting, account_id, request.definition_id
            )
        except LinkDefinitionNotFound:
            other = INCOME if fitting is COST else COST
            try:
                stray = recurring_service.owned(
                    session, other, account_id, request.definition_id
                )
            except NotOwned:
                pass
            else:
                raise _refuse_kind(stray, type, wallets) from None
            raise
    if definition.frozen:
        raise _frozen_link_error(definition)
    return definition


def _resolve_links(
    session: Session,
    account_id: int,
    requests: Sequence[LinkRequest],
    *,
    type: str,
    wallets: Sequence[Wallet],
    existing: Sequence[RecurringLink] = (),
) -> tuple[set[int], list[RecurringLink]]:
    """Turn the list a write asks for into what the Transaction ends with
    (ADR-0041): the ids of the `existing` links it keeps — pins untouched,
    whatever became of their definition since (a frozen one stays linked,
    ADR-0028) — and the new links, in list order, each pinned on its
    definition's oldest Unpaid, un-Skipped Occurrence. The links the write
    drops count as freed, and each new link sees the pins made before it in
    the same write, so the same definition twice pays its next two
    Occurrences and remove-and-re-add lands on the same one. Writes
    nothing: any entry that cannot be made raises before anything changes.
    A link id that is not one of `existing` — another Transaction's, or any
    at all on a create — is refused, and so is one listed twice: a link is
    one row, kept once."""
    by_id = {link.id: link for link in existing}
    kept: set[int] = set()
    for request in requests:
        if request.link_id is None:
            continue
        if request.link_id not in by_id:
            raise TransactionRuleError(
                "That Recurring link does not belong to this Transaction",
                code="transaction.link_not_on_transaction",
            )
        if request.link_id in kept:
            name = recurring_service.linked_definition(
                session, by_id[request.link_id]
            ).name
            raise TransactionRuleError(
                f'The Recurring link to "{name}" is listed twice',
                code="transaction.link_listed_twice",
                name=name,
            )
        kept.add(request.link_id)
    definitions = [
        _definition_for(session, account_id, request, type, wallets)
        for request in requests
        if request.link_id is None
    ]
    dropped = [link.id for link in existing if link.id not in kept]
    timelines: dict[tuple[Kind, int], Timeline] = {}
    new: list[RecurringLink] = []
    for definition in definitions:
        key = (kind_of(definition), definition.id)
        timeline = timelines.get(key)
        if timeline is None:
            timeline = timeline_for(session, definition, exclude_link_ids=dropped)
        pin = timeline.oldest_unpaid()
        if pin is None:
            raise _frozen_link_error(definition)
        timelines[key] = timeline.paying(pin)
        new.append(_link_to(definition, pin))
    return kept, new


def _set_links(
    session: Session,
    account_id: int,
    transaction: Transaction,
    requests: Sequence[LinkRequest],
) -> None:
    """Make the stored Transaction's links the requested list: resolve
    first, then drop what the list leaves out and append the new ones. The
    removals are flushed before the additions: a flush inserts before it
    deletes, and a new link landing on the Occurrence a dropped one frees
    would trip the one-payer-per-Occurrence index. Kept links come first,
    new ones after, in list order."""
    kept, new = _resolve_links(
        session,
        account_id,
        requests,
        type=transaction.type,
        wallets=_wallets_of(session, transaction),
        existing=transaction.links,
    )
    if len(kept) != len(transaction.links):
        transaction.links[:] = [link for link in transaction.links if link.id in kept]
        session.flush()
    transaction.links.extend(new)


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


def _wallets_of(session: Session, transaction: Transaction) -> tuple[Wallet, ...]:
    """The Wallets a stored Transaction touches: the one of an Expense or
    Income, or a Transfer's Source and Destination. Type and Wallets never
    change on edit, so they are the pair the kind of its links follows
    from (ADR-0027)."""
    if transaction.type == TransactionType.TRANSFER.value:
        return _transfer_leg_wallets(session, transaction)
    wallet = session.get(Wallet, transaction.wallet_id)
    assert wallet is not None  # never hard-deleted (ADR-0002)
    return (wallet,)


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
) -> tuple[Wallet, ...]:
    """Every CONTEXT.md rule a create must satisfy but the ones of its
    Recurring links (`_resolve_links`, which needs the Wallets found here),
    without locking or inserting. Returns the Wallets the create touches —
    a Transfer's Source and Destination, in that order (the caller locks
    them before writing). `create_transaction` and the import pipeline's preview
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
) -> None:
    """Run every rule a create must satisfy, writing nothing. The import
    pipeline's preview validates rows through this so they are judged by the
    same rules as a typed Transaction; `create_transaction` runs the same
    checks and then locks and inserts. Imports never carry a Recurring
    link (ADR-0015: imported rows stay ordinary Transactions)."""
    _check_create_rules(
        session,
        account_id,
        type=type,
        wallet_id=wallet_id,
        source_wallet_id=source_wallet_id,
        destination_wallet_id=destination_wallet_id,
        category_id=category_id,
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
    links: Iterable[LinkRequest | Mapping[str, Any]] | None = None,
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
    )
    # Each link pays its definition's oldest Unpaid Occurrence at link time
    # (ADR-0041) — on a Transfer too, when its pair and direction qualify
    # (ADR-0027). The pins are stored on the links — never recomputed by
    # later edits — and the partial unique indexes on the links
    # (definition, Occurrence date, one per kind) guard the "one payer per
    # Occurrence" invariant against a concurrent double-link race. A new
    # Transaction has no link to keep: an entry naming a link id is refused.
    _, new_links = _resolve_links(
        session, account_id, link_requests(links), type=type, wallets=wallets
    )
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
    transaction.links.extend(new_links)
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
    if "links" in changes:
        # The complete list the Transaction should end with (ADR-0041);
        # null is the empty list. Absent, the stored links are untouched:
        # an edit of the date or the amount never moves a pin.
        _set_links(session, account_id, transaction, link_requests(changes["links"]))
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
    links: Sequence[Mapping[str, Any]] = (),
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
    3. For each Recurring link it carried, verify the pinned Occurrence
       is still unpaid (not paid by another Transaction).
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
        wallets: tuple[Wallet, ...] = (source, destination)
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
        wallets = (wallet,)

    if category_id is not None:
        owned_or_raise(session, Category, account_id, category_id)

    # The original pins come back exactly (ADR-0031): each link is replayed
    # as the client kept it — its kind, its definition, its Occurrence —
    # and that Occurrence must still be free on the definition's Timeline,
    # or the undo fails with an explicit message rather than re-linking
    # elsewhere. The kind must be the one the Transaction carries. Every
    # link is checked before anything is written, so the undo comes back
    # whole or not at all (issue #170); a list naming one Occurrence twice
    # — no Transaction ever carried that — is refused here by name rather
    # than by the one-payer-per-Occurrence index.
    replayed: list[tuple[Definition, DateObj | None]] = []
    seen: set[tuple[Kind, int, str]] = set()
    for entry in links:
        kind = _KINDS[entry["kind"]]
        definition = _owned_definition(session, kind, account_id, entry["definition_id"])
        if kind is not _fitting_kind(type, wallets):
            raise _refuse_kind(definition, type, wallets)
        pinned: str | None = entry.get("occurrence_date")
        if pinned is not None:
            if (kind, definition.id, pinned) in seen:
                raise TransactionRuleError(
                    f"A Transaction cannot pay the same Occurrence twice: the "
                    f'recurring {kind.noun} "{definition.name}" on {pinned}',
                    code="transaction.link_occurrence_twice",
                    name=definition.name,
                    date=pinned,
                )
            seen.add((kind, definition.id, pinned))
        _check_pin_free(session, definition, pinned)
        replayed.append(
            (definition, DateObj.fromisoformat(pinned) if pinned else None)
        )

    # Lock wallets in ascending id order
    lock_wallets(session, *(w.id for w in wallets))

    # Check id not already taken
    if session.get(Transaction, transaction_id) is not None:
        raise TransactionRuleError(
            "Transaction id already exists", code="transaction.id_taken"
        )

    # Re-insert with explicit id via raw SQL
    rome_dt = from_rome_day(date)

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

    # The links come back as new rows on the original pins (issue #164): a
    # link's own id is not replayed, only its definition and Occurrence, in
    # the order given. Flushed here so the re-read below finds them.
    for definition, occurrence in replayed:
        link = _link_to(definition, occurrence)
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
