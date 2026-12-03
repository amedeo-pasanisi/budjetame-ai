"""Who to tell after a write (issue #148, ADR-0037): the one call a handler
makes when what it wrote is seen by other Accounts.

    signal: ChangeSignal = Depends()
    ...
    group_service.rename_member(session, group, member, payload.name)
    signal.group(group)

The rule: **every write that changes a Group, or creates, changes or
removes another Account's Draft, signals exactly the Accounts it reached**
— `signal.group(group)` for anything a Group's page shows (every other
Account claiming a Member of it), `signal.shared_expense(id)` for the same
when the handler holds a Draft or a Transaction rather than the Group (a
side turning Approved), `signal.accounts(ids)` for a write that reaches
named Accounts outside a Group's page (a mirror). The acting Account is never
signalled: its own app re-reads after its own write (ADR-0022). A write
that only touches the caller's own data (their Wallets, links, Transactions,
their own Drafts) signals nobody.

Call it **after the service has committed**: an app signalled earlier would
re-read the old state. When the write removes the caller from the Group
(leaving, deleting the Account), collect the Accounts first with
`others_in_group` and pass them to `signal.accounts` after the commit.

`tests/test_change_signal.py` lists every write route of the app as either
signalling or own-data-only and fails on a route it does not know: a new
write must be classified there, and a signalling one covered by a test with
the recording notifier.
"""

from collections.abc import Iterable

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.auth import get_current_account
from app.deps import get_session
from app.models import Account, Group
from app.services import groups as group_service


class ChangeSignal:
    """A request's way to tell other Accounts' open apps that something
    changed. A FastAPI dependency: it carries the notifier, the request's
    session and the acting Account, so a handler only names what it
    touched."""

    def __init__(
        self,
        request: Request,
        account: Account = Depends(get_current_account),
        session: Session = Depends(get_session),
    ) -> None:
        self._notifier = request.app.state.change_notifier
        self._actor_id = account.id
        self._session = session

    def group(self, group: Group) -> None:
        """Something a Group's page shows changed: tell every other Account
        that claims a Member of it. Read after the commit, so an Account
        that has just joined or been added is included."""
        self.accounts(
            group_service.others_in_group(self._session, group.id, self._actor_id)
        )

    def shared_expense(self, shared_expense_id: int | None) -> None:
        """One Account's side of a Shared Expense changed — it Approved a
        Draft that came from it: the Group's page shows that, so this is
        `group` for the Shared Expense's Group. `None` (a Draft or a
        Transaction that comes from no Shared Expense) signals nobody, so
        a handler can pass the column as it is."""
        if shared_expense_id is None:
            return
        group_id = group_service.group_id_of_shared_expense(
            self._session, shared_expense_id
        )
        if group_id is not None:
            self.accounts(
                group_service.others_in_group(self._session, group_id, self._actor_id)
            )

    def accounts(self, account_ids: Iterable[int]) -> None:
        """Tell these Accounts — the ones whose Drafts the write created,
        changed or removed. The acting Account is left out."""
        affected = set(account_ids) - {self._actor_id}
        if affected:
            self._notifier.notify(affected)
