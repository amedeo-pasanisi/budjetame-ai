"""The live signal's stream (issue #159, ADR-0040): `GET /changes`, one
Server-Sent Events stream per open app. It emits a bare `changed` event —
no payload, ever — when another Account did something the caller's data
shows (a Contact link made or cut, a mirrored Draft Transaction); the app
then re-reads its own data (ADR-0022).

Authenticated like every other request, with the bearer header — which is
why the app reads it with `fetch` and not with `EventSource`, which cannot
send one.

The only async route of the app: a stream lives for as long as the app is
open, and must hold neither a thread of the pool nor a database connection
meanwhile. So it does not depend on `get_current_account` (whose session
would stay checked out until the response ends): the Account is looked up
in a session of its own, closed before the first byte is sent.
"""

import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import sessionmaker

from app.change_notifier import ChangeNotifier
from app.deps import bearer_scheme, get_change_notifier
from app.models import Account
from app.security import decode_access_token

router = APIRouter(tags=["changes"])

# A comment line sent while nothing changes: it keeps proxies from closing
# an idle connection, and writing to a connection the app has dropped is
# how the server learns the stream is over.
KEEP_ALIVE_SECONDS = 20.0

_CHANGED = "event: changed\ndata:\n\n"


def _account_id_or_401(
    sessions: sessionmaker, credentials: HTTPAuthorizationCredentials | None
) -> int:
    """The id of the Account behind a valid bearer token, or 401 — the rule
    of `get_current_account`, in a session that ends here."""
    account_id = (
        decode_access_token(credentials.credentials) if credentials is not None else None
    )
    if account_id is not None:
        with sessions() as session:
            if session.get(Account, account_id) is not None:
                return account_id
    raise HTTPException(
        status_code=401,
        detail="Incorrect email or password",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _events(notifier: ChangeNotifier, account_id: int) -> AsyncIterator[str]:
    subscription = notifier.subscribe(account_id)
    try:
        yield ": connected\n\n"
        while True:
            try:
                await asyncio.wait_for(subscription.changed(), KEEP_ALIVE_SECONDS)
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"
            else:
                yield _CHANGED
    finally:
        subscription.close()


@router.get("/changes")
async def stream_changes(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    notifier: ChangeNotifier = Depends(get_change_notifier),
) -> StreamingResponse:
    account_id = await run_in_threadpool(
        _account_id_or_401, request.app.state.sessionmaker, credentials
    )
    return StreamingResponse(
        _events(notifier, account_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
