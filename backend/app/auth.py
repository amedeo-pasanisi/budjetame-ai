from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.change_notifier import ChangeNotifier
from app.auth_throttle import AuthThrottle
from app.deps import (
    bearer_scheme,
    client_address,
    get_auth_throttle,
    get_change_notifier,
    get_google_verifier,
    get_mailer,
    get_session,
)
from app.google_auth import GoogleVerifier
from app.mailer import EmailMessage, Mailer
from app.models import Account, PasswordResetToken
from app.services import accounts as account_service
from app.services import contact_links as contact_link_service
from app.schemas import (
    AccountOut,
    AuthConfigOut,
    ForgotPasswordRequest,
    GoogleSignInRequest,
    LanguageUpdate,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
)
from app.security import (
    account_for_token,
    create_access_token,
    hash_password,
    hash_reset_token,
    new_reset_token,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

_INVALID_CREDENTIALS = HTTPException(
    status_code=401,
    detail="Incorrect email or password",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_current_account(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: Session = Depends(get_session),
) -> Account:
    """The Account behind a valid bearer token, or 401."""
    if credentials is None:
        raise _INVALID_CREDENTIALS
    account = account_for_token(session, credentials.credentials)
    if account is None:
        raise _INVALID_CREDENTIALS
    return account


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    session: Session = Depends(get_session),
    throttle: AuthThrottle = Depends(get_auth_throttle),
    address: str = Depends(client_address),
) -> TokenResponse:
    """Sign in with email and password. Wrong passwords are counted per
    email and per address (`app.auth_throttle`): past the limit the door
    answers 429 (`app.auth_throttle.too_many_attempts_handler`) without
    looking at the password."""
    email = payload.email.lower()
    throttle.check_login(email, address)
    account = session.scalar(select(Account).where(Account.email == email))
    # A Google-provisioned Account (issue #81) has no password hash: any
    # password fails for it, exactly like an unknown email.
    if (
        account is None
        or account.password_hash is None
        or not verify_password(payload.password, account.password_hash)
    ):
        throttle.login_failed(email, address)
        raise _INVALID_CREDENTIALS
    throttle.login_succeeded(email)
    return TokenResponse(access_token=create_access_token(account))


@router.post("/register", response_model=TokenResponse)
def register(
    payload: RegisterRequest,
    session: Session = Depends(get_session),
    throttle: AuthThrottle = Depends(get_auth_throttle),
    address: str = Depends(client_address),
) -> TokenResponse:
    """Create an Account and sign it in (ADR-0020): email is the identity key,
    stored lowercased; a duplicate email is a 409, not a second Account.
    Registrations are counted per address (`app.auth_throttle`): 429 past
    the limit."""
    throttle.admit_registration(address)
    email = payload.email.lower()
    if session.scalar(select(Account).where(Account.email == email)) is not None:
        raise HTTPException(status_code=409, detail="An Account with this email already exists")
    account = Account(email=email, password_hash=hash_password(payload.password))
    session.add(account)
    session.commit()
    return TokenResponse(access_token=create_access_token(account))


@router.get("/config", response_model=AuthConfigOut)
def auth_config(request: Request) -> AuthConfigOut:
    """Public sign-in options for the auth screen (issue #81): the Google
    client id is public by design (it ships to the browser); empty means the
    frontend hides the Google button."""
    return AuthConfigOut(google_client_id=request.app.state.google_client_id)


@router.post("/google", response_model=TokenResponse)
def google_sign_in(
    payload: GoogleSignInRequest,
    session: Session = Depends(get_session),
    verifier: GoogleVerifier = Depends(get_google_verifier),
    notifier: ChangeNotifier = Depends(get_change_notifier),
) -> TokenResponse:
    """Sign in with Google (issue #81): the verifier checks the ID token's
    signature, issuer, and audience; the verified email is the identity key
    (ADR-0021) — an unknown email auto-provisions an Account (ADR-0020), a
    known one enters it, and an email Google has not verified is rejected.
    Entering an Account whose email nobody had proven yet makes it the
    owner's alone (`services.accounts.hand_over_to_owner`): the Accounts
    it was linked to are told, with the notifier — this module cannot use
    `ChangeSignal`, which imports it."""
    identity = verifier.verify(payload.id_token)
    if identity is None or not identity.email_verified:
        raise HTTPException(status_code=401, detail="Invalid Google sign-in")
    email = identity.email.lower()
    told: set[int] = set()
    account = session.scalar(select(Account).where(Account.email == email))
    if account is None:
        account = Account(email=email, password_hash=None, email_proven=True)
        session.add(account)
    elif not account.email_proven:
        # Registration took this email on trust: the Account becomes the
        # owner's alone (ADR-0021, amended).
        told = account_service.hand_over_to_owner(session, account)
    session.commit()
    if told:
        notifier.notify(told)
    return TokenResponse(access_token=create_access_token(account))


@router.post("/forgot-password", status_code=204)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: Session = Depends(get_session),
    mailer: Mailer = Depends(get_mailer),
    throttle: AuthThrottle = Depends(get_auth_throttle),
    address: str = Depends(client_address),
) -> Response:
    """Request a password-reset link (issue #83). Always succeeds — an
    unknown email must be indistinguishable from a known one, so the endpoint
    cannot be used to probe which emails have Accounts.

    Two limits keep it from filling a mailbox (`app.auth_throttle`): an
    address that asks too often is answered 429 whatever email it names,
    and a mailbox that already got its emails for the hour gets no more —
    with the same 204, so that says nothing either."""
    throttle.admit_reset_request(address)
    account = session.scalar(
        select(Account).where(Account.email == payload.email.lower())
    )
    if account is not None and throttle.admit_reset_email(account.email):
        # One live link per Account: the one of an earlier email is
        # withdrawn, and no row outlives its use for long.
        session.execute(
            delete(PasswordResetToken).where(
                PasswordResetToken.account_id == account.id
            )
        )
        token = new_reset_token()
        expires_at = datetime.now(timezone.utc) + timedelta(
            minutes=request.app.state.password_reset_expire_minutes
        )
        session.add(
            PasswordResetToken(
                account_id=account.id,
                token_hash=hash_reset_token(token),
                expires_at=expires_at,
            )
        )
        session.commit()
        link = f"{request.app.state.public_base_url}/reset-password?token={token}"
        mailer.send(
            EmailMessage(
                to=account.email,
                subject="Reset your Budjetame password",
                body=(
                    "Someone asked to reset your Budjetame password. "
                    f"Click this link to choose a new one:\n\n{link}\n\n"
                    "The link works once and expires after "
                    f"{request.app.state.password_reset_expire_minutes} minutes.\n"
                    "If you didn't ask for this, ignore the email."
                ),
            )
        )
    return Response(status_code=204)


@router.post("/reset-password", status_code=204)
def reset_password(
    payload: ResetPasswordRequest,
    session: Session = Depends(get_session),
    throttle: AuthThrottle = Depends(get_auth_throttle),
) -> Response:
    """Set a new password with a reset token (issue #83). The token is
    consumed before the password is applied — a used, expired, or forged
    token is a 400 with a friendly detail. The reset ends every session
    opened before it."""
    row = session.scalar(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == hash_reset_token(payload.token)
        )
    )
    if row is None or row.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=400, detail="This reset link is invalid or has expired"
        )
    account = session.get(Account, row.account_id)
    if account is None:
        raise HTTPException(
            status_code=400, detail="This reset link is invalid or has expired"
        )
    session.delete(row)  # single-use: consumed before applying
    account.password_hash = hash_password(payload.new_password)
    account_service.prove_by_reset(account)
    # The owner is in by their mailbox: wrong passwords typed before —
    # theirs or anyone's — no longer keep them out (`app.auth_throttle`).
    throttle.login_succeeded(account.email)
    session.commit()
    return Response(status_code=204)


@router.delete("/me", status_code=204)
def delete_me(
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    notifier: ChangeNotifier = Depends(get_change_notifier),
) -> Response:
    """Delete the signed-in Account and everything scoped to it (issue #84):
    the schema cascades every owned row (ondelete=CASCADE), and the JWT dies
    with the Account — a deleted Account's token and credentials stop working.

    The cascade cuts every Contact link of the Account with the pending
    mirrored Drafts between it and each other side; the others keep their
    Contact Wallets and Transactions and are told (issue #160). This module
    cannot use `ChangeSignal` (it imports this one), so it takes the
    notifier: the Accounts are read before the delete."""
    others = contact_link_service.linked_accounts(session, account.id)
    session.delete(account)
    session.commit()
    if others:
        notifier.notify(others)
    return Response(status_code=204)


@router.get("/me", response_model=AccountOut)
def me(account: Account = Depends(get_current_account)) -> Account:
    return account


@router.get("/me/language")
def get_language(
    account: Account = Depends(get_current_account),
) -> dict[str, str]:
    """The Account's display Locale (issue #114): `en` or `it`, stored on
    the Account and served identically to every client."""
    return {"language": account.language}


@router.put("/me/language", status_code=204)
def update_language(
    payload: LanguageUpdate,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> Response:
    """Set the Account's display Locale (issue #114). Accepted values:
    `en` (English) or `it` (Italian). Cross-account isolation is the
    same as every other endpoint: the bearer token scopes the write."""
    account.language = payload.language
    session.commit()
    return Response(status_code=204)
