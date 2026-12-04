from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.change_notifier import ChangeNotifier
from app.deps import (
    bearer_scheme,
    get_change_notifier,
    get_google_verifier,
    get_mailer,
    get_session,
)
from app.google_auth import GoogleVerifier
from app.mailer import EmailMessage, Mailer
from app.models import Account, PasswordResetToken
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
from app.services import groups as group_service
from app.services import mirrors as mirror_service
from app.security import (
    create_access_token,
    decode_access_token,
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
    account_id = decode_access_token(credentials.credentials)
    if account_id is None:
        raise _INVALID_CREDENTIALS
    account = session.get(Account, account_id)
    if account is None:
        raise _INVALID_CREDENTIALS
    return account


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, session: Session = Depends(get_session)) -> TokenResponse:
    account = session.scalar(select(Account).where(Account.email == payload.email.lower()))
    # A Google-provisioned Account (issue #81) has no password hash: any
    # password fails for it, exactly like an unknown email.
    if (
        account is None
        or account.password_hash is None
        or not verify_password(payload.password, account.password_hash)
    ):
        raise _INVALID_CREDENTIALS
    return TokenResponse(access_token=create_access_token(account.id))


@router.post("/register", response_model=TokenResponse)
def register(payload: RegisterRequest, session: Session = Depends(get_session)) -> TokenResponse:
    """Create an Account and sign it in (ADR-0020): email is the identity key,
    stored lowercased; a duplicate email is a 409, not a second Account."""
    email = payload.email.lower()
    if session.scalar(select(Account).where(Account.email == email)) is not None:
        raise HTTPException(status_code=409, detail="An Account with this email already exists")
    account = Account(email=email, password_hash=hash_password(payload.password))
    session.add(account)
    session.commit()
    return TokenResponse(access_token=create_access_token(account.id))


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
) -> TokenResponse:
    """Sign in with Google (issue #81): the verifier checks the ID token's
    signature, issuer, and audience; the verified email is the identity key
    (ADR-0021) — an unknown email auto-provisions an Account (ADR-0020), a
    known one enters it, and an email Google has not verified is rejected."""
    identity = verifier.verify(payload.id_token)
    if identity is None or not identity.email_verified:
        raise HTTPException(status_code=401, detail="Invalid Google sign-in")
    email = identity.email.lower()
    account = session.scalar(select(Account).where(Account.email == email))
    if account is None:
        account = Account(email=email, password_hash=None)
        session.add(account)
        session.commit()
    return TokenResponse(access_token=create_access_token(account.id))


@router.post("/forgot-password", status_code=204)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: Session = Depends(get_session),
    mailer: Mailer = Depends(get_mailer),
) -> Response:
    """Request a password-reset link (issue #83). Always succeeds — an
    unknown email must be indistinguishable from a known one, so the endpoint
    cannot be used to probe which emails have Accounts."""
    account = session.scalar(
        select(Account).where(Account.email == payload.email.lower())
    )
    if account is not None:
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
    payload: ResetPasswordRequest, session: Session = Depends(get_session)
) -> Response:
    """Set a new password with a reset token (issue #83). The token is
    consumed before the password is applied — a used, expired, or forged
    token is a 400 with a friendly detail."""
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

    Its claims are released as by leaving each Group (issue #145): its
    Members stay as names with their Shares and payments, and a Group it
    was the last Account of is removed, in the same database transaction.

    Its Members go back to unclaimed, which the other Accounts of its Groups
    see: they are collected before the delete — afterwards nothing says
    which Groups it was in — and signalled after the commit (issue #148).
    The notifier is taken directly: `ChangeSignal` depends on this module."""
    affected = group_service.accounts_sharing_a_group(session, account.id)
    # The mirrors of its Transactions still pending elsewhere go with it,
    # and so does its half of every pair (issue #146).
    affected |= mirror_service.counterparts(session, account.id, inbox=True)
    group_service.release_all_claims(session, account.id)
    session.delete(account)
    session.commit()
    if affected:
        notifier.notify(affected)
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
