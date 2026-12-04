"""The key Draft Transactions that belong together share (ADR-0039). It is
stored on each Draft (`DraftTransaction.bundle_key`), so it is a string
that says both the kind of thing it is about and which one. This module is
the only place that writes or reads that string.
"""

import secrets

_MIRROR = "mirror:"
_SHARED_EXPENSE = "shared-expense:"


def new_shared_expense() -> str:
    """A fresh key for the Drafts one Shared Expense the Assistant wrote
    (issue #161): nothing is stored for the Shared Expense itself, so the
    key is a random token, not an id."""
    return f"{_SHARED_EXPENSE}{secrets.token_hex(16)}"


def is_shared_expense(bundle_key: str | None) -> bool:
    """True for the key of a Shared Expense the Assistant wrote: its
    Drafts are Approved and Discarded whole, never one by one."""
    return bundle_key is not None and bundle_key.startswith(_SHARED_EXPENSE)


def of_mirror(mirror_key: str) -> str:
    """The key of the Drafts about one mirrored pair: the mirror itself,
    then a replacement or a removal of the Account's half (issue #158)."""
    return f"{_MIRROR}{mirror_key}"


def mirror_key_of(bundle_key: str | None) -> str | None:
    """The key of the mirrored pair a bundle is about; None for a bundle
    of any other kind."""
    if bundle_key is None or not bundle_key.startswith(_MIRROR):
        return None
    return bundle_key.removeprefix(_MIRROR)
