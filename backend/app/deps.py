from collections.abc import Iterator

from fastapi import Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.assistant_catalogue import CatalogueFetcher
from app.assistant_bounds import AssistantRuntime
from app.assistant_seam import AssistantModelFactory
from app.auth_throttle import AuthThrottle
from app.change_notifier import ChangeNotifier
from app.google_auth import GoogleVerifier
from app.mailer import Mailer

bearer_scheme = HTTPBearer(auto_error=False)


def get_session(request: Request) -> Iterator[Session]:
    """One DB session per request, scoped to the app's sessionmaker."""
    session: Session = request.app.state.sessionmaker()
    try:
        yield session
    finally:
        session.close()


def get_google_verifier(request: Request) -> GoogleVerifier:
    """The app's Google ID-token verifier (issue #81): the real one in
    production, whatever tests injected via create_app."""
    return request.app.state.google_verifier


def get_mailer(request: Request) -> Mailer:
    """The app's mailer (issue #83): SmtpMailer when configured, LoggingMailer
    in dev, whatever tests injected via create_app."""
    return request.app.state.mailer


def get_assistant_key_secret(request: Request) -> str:
    """The server secret the Assistant Key is encrypted under (ADR-0035,
    issue #126): settings in production, whatever tests injected via
    create_app."""
    secret: str = request.app.state.assistant_key_secret
    return secret


def get_catalogue_fetcher(request: Request) -> CatalogueFetcher:
    """The Assistant's catalogue fetcher (ADR-0035, issue #127): the httpx
    one in production, whatever tests injected via create_app."""
    fetcher: CatalogueFetcher = request.app.state.catalogue_fetcher
    return fetcher
def get_assistant_model_factory(request: Request) -> AssistantModelFactory:
    """The provider seam of the Assistant (ADR-0035, issue #128): the
    per-provider adapter lookup in production, whatever tests injected via
    create_app (a scripted fake)."""
    factory: AssistantModelFactory = request.app.state.assistant_model_factory
    return factory


def get_assistant_runtime(request: Request) -> AssistantRuntime:
    """The Assistant's bounds, clock and turns-per-hour window (ADR-0035,
    issue #129): settings and the system clock in production, whatever
    tests injected via create_app."""
    runtime: AssistantRuntime = request.app.state.assistant_runtime
    return runtime


def get_change_notifier(request: Request) -> ChangeNotifier:
    """The app's change notifier (ADR-0040, issue #159): the in-process one
    in production, whatever tests injected via create_app (a recording
    fake). Handlers signal through `app.change_signal.ChangeSignal`; only
    the stream and a handler that cannot use it take the notifier itself."""
    notifier: ChangeNotifier = request.app.state.change_notifier
    return notifier


def get_auth_throttle(request: Request) -> AuthThrottle:
    """The limits on the auth doors (`app.auth_throttle`): the settings on
    the system clock in production, whatever tests injected via create_app."""
    throttle: AuthThrottle = request.app.state.auth_throttle
    return throttle


def client_address(request: Request) -> str:
    """Where a request comes from, as far as the server can tell: the peer
    uvicorn reports (the visitor's address behind Caddy, see
    `app.auth_throttle`)."""
    return request.client.host if request.client is not None else "unknown"
