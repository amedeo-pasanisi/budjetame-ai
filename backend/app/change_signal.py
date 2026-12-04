"""Who to tell after a write (issue #159, ADR-0040): the one call a handler
makes when what it wrote is seen by another Account.

    signal: ChangeSignal = Depends()
    ...
    other = contact_link_service.cut_link(session, wallet)
    signal.counterpart(other)

The rule: **every write that makes or cuts a Contact link, or creates,
changes or removes another Account's Draft Transaction, or turns a side
Approved, signals exactly the Accounts it reached** — `signal.counterpart`
with what `contact_links.counterpart` or `cut_link` answered (None, a
Wallet with no link, signals nobody, so a handler passes it as it is),
`signal.accounts(ids)` when the handler holds Account ids. The acting
Account is never signalled: its own app re-reads after its own write
(ADR-0022). A write that only touches the caller's own data (their
Wallets, invitations, Transactions, their own Drafts) signals nobody.

Call it **after the service has committed**: an app signalled earlier would
re-read the old state. When the write removes what says who the other side
is (cutting the link, deleting the Wallet or the Account), read the
counterpart first and signal after the commit.

`tests/test_change_signal.py` lists every write route of the app as either
signalling or own-data-only and fails on a route it does not know: a new
write must be classified there, and a signalling one covered by a test with
the recording notifier (`conftest.recorded`).
"""

from collections.abc import Iterable

from fastapi import Depends, Request

from app.auth import get_current_account
from app.change_notifier import ChangeNotifier
from app.models import Account
from app.services.contact_links import Counterpart


class ChangeSignal:
    """A request's way to tell other Accounts' open apps that something
    changed. A FastAPI dependency: it carries the notifier and the acting
    Account, so a handler only names whom its write reached."""

    def __init__(
        self,
        request: Request,
        account: Account = Depends(get_current_account),
    ) -> None:
        self._notifier: ChangeNotifier = request.app.state.change_notifier
        self._actor_id = account.id

    def counterpart(self, other: Counterpart | None) -> None:
        """The other side of a Contact link the write went over. None — the
        Wallet carries no link — signals nobody."""
        if other is not None:
            self.accounts([other.account_id])

    def accounts(self, account_ids: Iterable[int]) -> None:
        """Tell these Accounts. The acting Account is left out."""
        affected = set(account_ids) - {self._actor_id}
        if affected:
            self._notifier.notify(affected)
