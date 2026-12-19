"""Per-Account invariants shared by every resource (issue #18).

ADR-0003: all data is scoped to the single Account, and foreign data is
indistinguishable from absent data — one ownership check serves Wallets,
Categories, Transactions and Recurring Costs, at both the HTTP layer (403)
and the service layer (NotOwned). Names are unique case-insensitively within
the Account (Wallets, Recurring Costs) or within the Account and Type
(Categories) — one name-availability check serves all of them.
"""

from typing import Any, Protocol, TypeVar

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session


class NotOwned(Exception):
    """A row belongs to another Account, or does not exist: the two are
    indistinguishable (ADR-0003)."""


class Scoped(Protocol):
    """Any row owned by an Account (every resource model)."""

    id: Any
    account_id: Any


class Named(Scoped, Protocol):
    """A row with a per-Account unique name (Wallets, Categories, Recurring
    Costs). Not every named row carries a Type — `named_row`'s `type_value`
    asks for it and only then touches the column."""

    name: Any


T = TypeVar("T", bound=Scoped)
TNamed = TypeVar("TNamed", bound=Named)


def owned_or_raise(
    session: Session, model: type[T], account_id: int, resource_id: int
) -> T:
    """The Account's row of `model`, or `NotOwned` — including when the row
    does not exist, so foreign data is never distinguishable from absent data
    (ADR-0003)."""
    row = session.get(model, resource_id)
    if row is None or row.account_id != account_id:
        raise NotOwned()
    return row


def ensure_id_was_issued(session: Session, model: type[Scoped], row_id: int) -> None:
    """Raise `NotOwned` unless the table of `model` has already given
    `row_id` out. An undo re-inserts a deleted row under its own id
    (ADR-0031, ADR-0034), and that id is the caller's word: one the
    sequence never reached names no row anybody deleted. Inserting it
    anyway would let one Account put a row at the top of the id range and
    leave the sequence, which every Account shares, nowhere to go.

    An id at or below the sequence needs no re-sync afterwards — the
    sequence is already past it."""
    table = model.__tablename__  # type: ignore[attr-defined]
    last_issued = session.scalar(
        text(
            "SELECT pg_sequence_last_value("
            "pg_get_serial_sequence(:table, 'id')::regclass)"
        ),
        {"table": table},
    )
    if row_id < 1 or last_issued is None or row_id > last_issued:
        raise NotOwned()


def named_row(
    session: Session,
    model: type[TNamed],
    account_id: int,
    name: str,
    *,
    type_value: str | None = None,
    exclude_id: int | None = None,
) -> TNamed | None:
    """The Account's row of `model` already holding `name`,
    case-insensitively, or None. `type_value` scopes the match within a Type
    (Categories: names are unique per Account and Type); `exclude_id` ignores
    the row being renamed (its own name must not count against it)."""
    stmt = select(model).where(
        model.account_id == account_id,
        func.lower(model.name) == func.lower(name),
    )
    if type_value is not None:
        stmt = stmt.where(getattr(model, "type") == type_value)
    if exclude_id is not None:
        stmt = stmt.where(model.id != exclude_id)
    return session.scalar(stmt)


def name_is_taken(
    session: Session,
    model: type[TNamed],
    account_id: int,
    name: str,
    *,
    type_value: str | None = None,
    exclude_id: int | None = None,
) -> bool:
    """True when another row of `model` of the Account already has `name`,
    case-insensitively — `named_row` with the same scoping, reduced to the
    boolean every caller but the merge-offer lookup needs."""
    return (
        named_row(
            session,
            model,
            account_id,
            name,
            type_value=type_value,
            exclude_id=exclude_id,
        )
        is not None
    )
