"""The key the Draft Transactions of one bundle share (ADR-0039): what one
origin means for one Account, Approved whole. It is stored on each Draft
(`DraftTransaction.bundle_key`) and sent back by the client to Approve the
bundle, so it is a string that says both the kind of origin and which one.
This module is the only place that writes or reads that string.
"""

_SHARED_EXPENSE = "shared-expense:"
_MIRROR = "mirror:"


def of_shared_expense(shared_expense_id: int) -> str:
    """The key of the Drafts one Shared Expense gives an Account."""
    return f"{_SHARED_EXPENSE}{shared_expense_id}"


def of_mirror(mirror_key: str) -> str:
    """The key of the Drafts about one mirrored pair: the mirror itself,
    then a replacement or a removal of the Account's half."""
    return f"{_MIRROR}{mirror_key}"


def mirror_key_of(bundle_key: str | None) -> str | None:
    """The key of the mirrored pair a bundle is about; None for a bundle
    of any other origin."""
    if bundle_key is None or not bundle_key.startswith(_MIRROR):
        return None
    return bundle_key.removeprefix(_MIRROR)
