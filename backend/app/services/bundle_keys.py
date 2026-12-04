"""The key Draft Transactions that belong together share (ADR-0039). It is
stored on each Draft (`DraftTransaction.bundle_key`), so it is a string
that says both the kind of thing it is about and which one. This module is
the only place that writes or reads that string.
"""

_MIRROR = "mirror:"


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
