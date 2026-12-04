"""The change-notifier seam (issue #159, ADR-0040): besides what a Contact
link carries, the one thing that crosses from one Account to another is a
contentless "something changed", sent to the open apps of the Accounts a
write reached. It never says what changed: the app re-reads its own data,
as after a write of its own (ADR-0022). It is not a notification — a
closed app learns nothing until it is opened.

`ChangeNotifier` is the protocol handlers signal through and the stream
(`app/changes.py`) listens on. Tests inject a recording fake through
`create_app`; production uses `InProcessChangeNotifier`, which lives in the
one server process, like the Assistant's turn window (ADR-0035): a signal
only reaches streams held by the same process, and a restart drops them —
the app reconnects and re-reads once, so nothing is missed for long.

Handlers do not call the notifier directly: they go through
`app.change_signal.ChangeSignal`, which leaves the acting Account out.
"""

import asyncio
import threading
from collections.abc import Iterable
from typing import Protocol


class ChangeSubscription(Protocol):
    """One open stream's ear on the notifier."""

    async def changed(self) -> None:
        """Return once the Account has been signalled since the last call.
        Signals that arrive between two calls collapse into one: the event
        carries nothing, so one re-read covers them all."""
        ...

    def close(self) -> None: ...


class ChangeNotifier(Protocol):
    """Tells the open apps of some Accounts that something changed."""

    def notify(self, account_ids: Iterable[int]) -> None:
        """Signal these Accounts. Called from request handlers, which run
        on the thread pool, after their write has been committed."""
        ...

    def subscribe(self, account_id: int) -> ChangeSubscription:
        """Start listening for the Account. Called on the event loop."""
        ...


class _InProcessSubscription:
    def __init__(self, notifier: "InProcessChangeNotifier", account_id: int) -> None:
        self._notifier = notifier
        self._account_id = account_id
        self._loop = asyncio.get_running_loop()
        self._event = asyncio.Event()

    def wake(self) -> None:
        """Called from any thread: the event belongs to the stream's loop,
        so it is set there."""
        try:
            self._loop.call_soon_threadsafe(self._event.set)
        except RuntimeError:
            # The loop is gone (the server is shutting down): there is
            # nobody left to tell, and a write must not fail over it.
            pass

    async def changed(self) -> None:
        await self._event.wait()
        self._event.clear()

    def close(self) -> None:
        self._notifier._drop(self._account_id, self)


class InProcessChangeNotifier:
    """Per-Account sets of open streams, in memory. Handlers signal from
    thread-pool threads while streams come and go on the event loop, so the
    registry is guarded by a lock and each wake-up is handed to the loop of
    the stream it is for."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscriptions: dict[int, set[_InProcessSubscription]] = {}

    def notify(self, account_ids: Iterable[int]) -> None:
        with self._lock:
            listening = [
                subscription
                for account_id in set(account_ids)
                for subscription in self._subscriptions.get(account_id, ())
            ]
        for subscription in listening:
            subscription.wake()

    def subscribe(self, account_id: int) -> ChangeSubscription:
        subscription = _InProcessSubscription(self, account_id)
        with self._lock:
            self._subscriptions.setdefault(account_id, set()).add(subscription)
        return subscription

    def _drop(self, account_id: int, subscription: _InProcessSubscription) -> None:
        with self._lock:
            listening = self._subscriptions.get(account_id)
            if listening is None:
                return
            listening.discard(subscription)
            if not listening:
                del self._subscriptions[account_id]
