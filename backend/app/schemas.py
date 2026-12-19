from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.assistant_seam import Message as AssistantMessage
from app.security import MAX_PASSWORD_BYTES
from app.services.bundle_keys import BundleKind
from app.models import (
    AssistantProvider,
    CategoryType,
    DraftOrigin,
    DraftPurpose,
    IntervalUnit,
    MirrorRole,
    MirrorState,
    MirrorWalletField,
    TransactionType,
    WalletType,
)


def _fits_bcrypt(password: str) -> str:
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(f"The password must be at most {MAX_PASSWORD_BYTES} bytes")
    return password


# A password an Account can have: eight characters or more, and no longer
# than bcrypt reads — a longer one is refused by name here, not hashed in
# part and not left to bcrypt's own exception.
NewPassword = Annotated[str, Field(min_length=8), AfterValidator(_fits_bcrypt)]


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RegisterRequest(BaseModel):
    email: EmailStr
    password: NewPassword


class GoogleSignInRequest(BaseModel):
    """The Google ID token (JWT) the frontend received from Google Identity
    Services (issue #81)."""

    id_token: str = Field(min_length=1)


class AuthConfigOut(BaseModel):
    """Public sign-in options for the auth screen: the Google client id, or
    empty when Google sign-in is not configured."""

    google_client_id: str


class ForgotPasswordRequest(BaseModel):
    """A request for a password-reset link (issue #83)."""

    email: EmailStr


class ResetPasswordRequest(BaseModel):
    """A password-reset submission: the token from the emailed link plus the
    new password."""

    token: str = Field(min_length=1)
    new_password: NewPassword


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    language: str


class AssistantSettingsIn(BaseModel):
    """Set or replace the Assistant Settings (ADR-0035, issue #126): the
    provider from the fixed list, the Assistant Key and an optional model id
    (empty or absent means the provider's default).

    Validated by the handler itself, not as a typed parameter: a Pydantic
    validation error echoes the offending input in the 422 body, and the
    key must never be echoed (app.assistant_settings strips it). `key`
    carries no constraint either: emptiness is a service rule (422 with a
    plain detail).
    """

    model_config = ConfigDict(extra="forbid")

    provider: AssistantProvider
    key: str
    model: str | None = None


class AssistantSettingsOut(BaseModel):
    """The status of the Assistant Settings: everything but the key."""

    model_config = ConfigDict(from_attributes=True)

    configured: bool
    provider: AssistantProvider | None
    model: str | None
    last4: str | None


class AssistantModelOut(BaseModel):
    """One model of the picker (issue #127): the id the Assistant Settings
    store, a label for the list, and whether the provider prices it at zero
    (prompt and completion both)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    label: str
    free: bool


class AssistantModelsOut(BaseModel):
    """`GET /assistant/models` (issue #127): the provider listed — so a
    client can drop a response for a provider it no longer shows — and its
    models in picker order."""

    provider: AssistantProvider
    models: list[AssistantModelOut]
class AssistantTurnIn(BaseModel):
    """One user turn (ADR-0035, issue #128): the transcript exactly as the
    client last received it — the previous turns' `transcript_tail`s joined,
    in the seam's neutral shape — plus the new user text. Nothing is stored
    server-side, so the transcript is the whole conversation."""

    model_config = ConfigDict(extra="forbid")

    transcript: list[AssistantMessage] = Field(default_factory=list)
    text: str = Field(min_length=1, max_length=4000)


class AssistantTurnOut(BaseModel):
    """The turn's answer: the written reply in the Account's Locale and the
    messages appended this turn (the user message first, then every
    assistant message and tool-result message), so the client's next
    transcript is the one it sent plus this tail."""

    model_config = ConfigDict(extra="forbid")

    reply: str
    transcript_tail: list[AssistantMessage]


class LanguageUpdate(BaseModel):
    """Change the Account's display Locale (issue #114).
    Accepted values: `en` (English) or `it` (Italian).
    The backend validates this so the frontend has a single source of truth.
    """

    model_config = ConfigDict(extra="forbid")

    language: Literal["en", "it"]


class WalletCreate(BaseModel):
    """Create a Wallet. A nonzero opening balance (>= EUR 0) seeds an Opening
    Balance Transaction; EUR 0 (the default) records none."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    type: WalletType
    opening_balance: Decimal = Field(default=Decimal("0.00"), ge=0)


class WalletUpdate(BaseModel):
    """Edit a Wallet. Only the name is editable; the type cannot change."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)


class WalletInvitationOut(BaseModel):
    """A Contact Wallet's pending invitation, for its owner (issue #155):
    the token the link `/join?invite=<token>` is built from, and the name
    typed on it."""

    token: str
    inviter_name: str


class WalletOut(BaseModel):
    """A Wallet as seen through the API, with its derived balance (ADR-0001)
    and its freeze state (ADR-0002). The default wallet list hides frozen
    Wallets; `?include_frozen=true` returns them with `frozen: true` so the
    history screen can reach their Transactions.

    Since issue #155 it also says what the Wallet has to do with a Contact
    link (ADR-0040): `linked` with `linked_name`, the name the other person
    is shown under — the one typed on the invitation for the Account that
    opened it, the Wallet's own name for the inviter — or the pending
    `invitation` it has out. Nothing of the other Account but that name."""

    id: int
    name: str
    type: WalletType
    balance: Decimal
    frozen: bool
    created_at: datetime
    linked: bool = False
    linked_name: str | None = None
    invitation: WalletInvitationOut | None = None

    @field_validator("balance")
    @classmethod
    def _balance_in_euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


class ContactInvitationCreate(BaseModel):
    """Create a Contact Wallet's invitation: the name the inviter goes by,
    which is all the opener is shown (issue #155)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)


class ContactInvitationPreview(BaseModel):
    """An invitation as the Account opening it sees it before accepting:
    the inviter's typed name, never an email or an id (ADR-0040)."""

    inviter_name: str


class ContactInvitationAccept(BaseModel):
    """Open an invitation with exactly one of: `wallet_id`, one of the
    caller's Contact Wallets, or `name`, which creates one. An existing
    Wallet is never matched by name (CONTEXT.md)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    wallet_id: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def _exactly_one(self) -> "ContactInvitationAccept":
        if (self.wallet_id is None) == (self.name is None):
            raise ValueError("Give exactly one of wallet_id and name")
        return self


class WalletUndoRequest(BaseModel):
    """The full Wallet row the client kept after a delete, sent back to
    re-insert the very same Wallet (ADR-0034, the Transaction undo pattern
    of ADR-0031): same id, same name and type, same creation time, still
    frozen. The derived balance travels along and is ignored — a deleted
    Wallet had no Transactions, so it is EUR 0 by construction. The Account
    is always the caller's, never the payload's."""

    id: int
    name: str = Field(min_length=1, max_length=80)
    type: WalletType
    balance: Decimal | None = None
    frozen: bool = True
    created_at: datetime


_HEX_COLOR = r"^#[0-9a-fA-F]{6}$"


class CategoryCreate(BaseModel):
    """Create a Category. `icon` is an optional short marker (e.g. an emoji);
    `color` is a hex string used to render the Category."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    type: CategoryType
    icon: str | None = Field(default=None, max_length=16)
    color: str = Field(pattern=_HEX_COLOR)


class CategoryUpdate(BaseModel):
    """Edit a Category: name, icon, or color. The type cannot change, and at
    least one editable field must be present. A `name` that collides with an
    existing same-Type Category is not applied: the endpoint answers 409 with
    a structured detail carrying the existing Category's id (`target_id`) and
    the count of Transactions on the renamed Category (`transaction_count`),
    the merge offer (ADR-0007). The merge itself is a separate confirmed call
    — POST /categories/{id}/merge."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=80)
    icon: str | None = Field(default=None, max_length=16)
    color: str | None = Field(default=None, pattern=_HEX_COLOR)

    @model_validator(mode="after")
    def _at_least_one_change(self) -> "CategoryUpdate":
        if self.name is None and self.icon is None and self.color is None:
            raise ValueError("at least one of name, icon, or color is required")
        return self


class CategoryMergeRequest(BaseModel):
    """The confirmed merge (ADR-0007): move the renamed Category's
    Transactions into the existing Category the rename collided with.
    `target_id` is the `target_id` the 409 conflict response carried; the
    target survives with its name, icon, and color."""

    model_config = ConfigDict(extra="forbid")

    target_id: int


class CategoryOut(BaseModel):
    """A Category as seen through the API."""

    id: int
    name: str
    type: CategoryType
    icon: str | None
    color: str
    created_at: datetime


_MAX_AMOUNT = Decimal("9999999999.99")  # matches the Numeric(12, 2) column

# Google place_ids run to 255 characters; the name is capped at the same
# generous bound (ADR-0005). The columns are unbounded TEXT — like
# `description`, the API enforces the length.
_MAX_PLACE_LENGTH = 255


def fmt_coord(value: Decimal | None) -> str | None:
    """Canonical shortest form of a coordinate ("41.9028", not "41.902800")."""
    if value is None:
        return None
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _valid_rome_day(value: str) -> str:
    """Accept only a real YYYY-MM-DD calendar day (in Europe/Rome)."""
    datetime.strptime(value, "%Y-%m-%d")  # ValueError -> 422
    return value


class RecurringLinkWrite(BaseModel):
    """One entry of the list of Recurring links a Transaction write wants
    the Transaction to end with (ADR-0041, issue #165). Exactly one of the
    two: `link_id` names a link the Transaction already has — it keeps the
    Occurrence it pays — and `definition_id` asks for a new link to that
    Recurring Cost or Recurring Income, which pays its oldest Unpaid,
    un-Skipped Occurrence. The kind is never sent: it follows from the
    Transaction's type and, for a Transfer, its direction (ADR-0027)."""

    model_config = ConfigDict(extra="forbid")

    link_id: int | None = None
    definition_id: int | None = None

    @model_validator(mode="after")
    def _names_one_thing(self) -> "RecurringLinkWrite":
        if (self.link_id is None) == (self.definition_id is None):
            raise ValueError("a link entry names either link_id or definition_id")
        return self


class RecurringLinkOut(BaseModel):
    """One Recurring link of a Transaction (ADR-0041): its own `id` — what
    a later write names to keep it — the `kind` of the definition, the
    `definition_id` (a Recurring Cost's or a Recurring Income's, by the
    kind) and `occurrence_date`, the Occurrence (its own date) the link
    paid at link time — stored, never recomputed."""

    id: int
    kind: Literal["cost", "income"]
    definition_id: int
    occurrence_date: str | None


class RecurringLinkUndo(BaseModel):
    """A link of a deleted Transaction as the client kept it — a
    `RecurringLinkOut` sent back (ADR-0031): the same definition on the
    same Occurrence comes back. The link's former `id` is accepted and
    ignored: the restored link is a new row."""

    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    kind: Literal["cost", "income"]
    definition_id: int
    occurrence_date: str | None = None

    @field_validator("occurrence_date")
    @classmethod
    def _occurrence_date_is_a_rome_day(cls, value: str | None) -> str | None:
        return None if value is None else _valid_rome_day(value)


class TransactionCreate(BaseModel):
    """Record an Expense, Income, or Transfer. Date is the calendar day in
    Europe/Rome ("YYYY-MM-DD"); the backend stores it as a UTC timestamp.
    Expense/Income use `wallet_id` (plus an optional matching `category_id`); a
    Transfer uses `source_wallet_id` and `destination_wallet_id` instead and
    never carries a Category (spec decision #6). `place_name`/`place_id` are
    the optional Place reference, carried alongside the coordinates (ADR-0005).
    `links` is the ordered list of Recurring links the Transaction pays
    (ADR-0041, issue #165): each entry names a definition of the kind the
    Transaction carries — a Recurring Cost for an Expense or a Transfer to
    a Contact Wallet, a Recurring Income for an Income or a Transfer from
    one (ADR-0027) — and pays its oldest Unpaid Occurrence at link time, in
    list order; the same definition twice pays its next two. Empty or
    omitted is no links. The rules live in the service, which can see the
    Wallet types and the definitions the schema cannot."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    type: Literal["expense", "income", "transfer"]
    amount: Decimal = Field(gt=0, le=_MAX_AMOUNT)
    date: str
    wallet_id: int | None = None
    source_wallet_id: int | None = None
    destination_wallet_id: int | None = None
    category_id: int | None = None
    links: list[RecurringLinkWrite] = Field(default_factory=list)
    description: str | None = Field(default=None, max_length=500)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)
    place_name: str | None = Field(
        default=None, min_length=1, max_length=_MAX_PLACE_LENGTH
    )
    place_id: str | None = Field(
        default=None, min_length=1, max_length=_MAX_PLACE_LENGTH
    )

    @field_validator("date")
    @classmethod
    def _date_is_a_rome_day(cls, value: str) -> str:
        return _valid_rome_day(value)

    @model_validator(mode="after")
    def _location_is_a_pair(self) -> "TransactionCreate":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be set together")
        return self

    @model_validator(mode="after")
    def _fields_match_the_type(self) -> "TransactionCreate":
        if self.type == "transfer":
            if self.wallet_id is not None or self.category_id is not None:
                raise ValueError(
                    "Transfers use source and destination Wallets and never "
                    "carry a Category"
                )
            if self.source_wallet_id is None or self.destination_wallet_id is None:
                raise ValueError("Transfers need source and destination Wallets")
        else:
            if self.wallet_id is None:
                raise ValueError("wallet_id is required for Expense and Income")
            if self.source_wallet_id is not None or self.destination_wallet_id is not None:
                raise ValueError(
                    "source and destination Wallets are only for Transfers"
                )
        return self


class TransactionUpdate(BaseModel):
    """Edit an Expense, Income, or Transfer. Type and Wallets cannot change; a
    field present in the payload is applied even when null (clearing it); a
    field absent is untouched. Transfers never carry a Category — the service
    rejects a `category_id` on them. A `place_name`/`place_id` present in the
    payload replaces the Place reference; null clears it (ADR-0005).
    `links` is the complete ordered list of Recurring links the Transaction
    should end with (ADR-0041, issue #165): an entry naming a `link_id`
    keeps that link and its pin, an entry naming a `definition_id` adds a
    link that pays the definition's oldest Unpaid Occurrence at that
    moment, and a link the list leaves out is removed, freeing its
    Occurrence — before the new ones resolve. Present as an empty list (or
    null) it removes every link; absent, the stored links are untouched — a
    date edit never moves a pin. One entry that cannot be made refuses the
    whole edit."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    amount: Decimal | None = Field(default=None, gt=0, le=_MAX_AMOUNT)
    date: str | None = None
    category_id: int | None = None
    links: list[RecurringLinkWrite] | None = None
    description: str | None = Field(default=None, max_length=500)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)
    place_name: str | None = Field(
        default=None, min_length=1, max_length=_MAX_PLACE_LENGTH
    )
    place_id: str | None = Field(
        default=None, min_length=1, max_length=_MAX_PLACE_LENGTH
    )

    @field_validator("date")
    @classmethod
    def _date_is_a_rome_day(cls, value: str | None) -> str | None:
        return _valid_rome_day(value) if value is not None else None

    @model_validator(mode="after")
    def _at_least_one_change(self) -> "TransactionUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        return self

    @model_validator(mode="after")
    def _location_is_a_pair(self) -> "TransactionUpdate":
        if "latitude" in self.model_fields_set or "longitude" in self.model_fields_set:
            if (self.latitude is None) != (self.longitude is None):
                raise ValueError("latitude and longitude must be set together")
        return self


class CategoryExpense(BaseModel):
    """One slice of the Dashboard's category pies (T11): a Category's
    Expenses or Incomes in the reference month. `category_id` is null for
    the "Uncategorized" slice — Transactions whose Category was deleted
    (spec decision #10) — and then `color` is null too: the frontend renders
    a neutral color for it. The slices always sum to the month's total for
    the pie's side."""

    category_id: int | None
    name: str
    icon: str | None
    color: str | None
    amount: Decimal

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


class DashboardSummary(BaseModel):
    """The Dashboard overview: Net Worth — the algebraic sum of all
    Wallet balances, Contact and frozen (always €0) Wallets included — and the
    reference month's (default: the current Europe/Rome month) Income and
    Expense totals. Opening Balance Transactions never count toward the
    statistics; Transfers are excluded by construction. `expenses_by_category`
    is the expense pie and `incomes_by_category` the income pie for the same
    month (T11) — the frontend toggles between them."""

    net_worth: Decimal
    month: str
    income: Decimal
    expenses: Decimal
    expenses_by_category: list[CategoryExpense]
    incomes_by_category: list[CategoryExpense]

    @field_validator("net_worth", "income", "expenses")
    @classmethod
    def _euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


class MonthBucket(BaseModel):
    """One bucket of a Dashboard trend (T12): a Europe/Rome month and the
    total Expenses (`kind` expense) or Incomes (`kind` income) recorded in
    it — or, on the savings trend (issue #135), the month's Monthly
    Savings, the one signed amount: negative when the month exceeded its
    Budget."""

    month: str
    amount: Decimal

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


class Trend(BaseModel):
    """A monthly trend over an inclusive month range (T12): one bucket per
    month, oldest first, bucketed in Europe/Rome server-side (US28).
    `expense-trend` serves Expenses and `income-trend` Incomes — same shape,
    zero-filled for months with no Transactions of the trend's kind, the
    frontend toggles between them. `savings-trend` reuses the shape for
    Monthly Savings (issue #135): derived from the Budget rather than
    summed from one Transaction type, and signed."""

    from_month: str
    to_month: str
    months: list[MonthBucket]


class BudgetView(BaseModel):
    """The Dashboard's Budget card (issue #65): a month's Budget frame —
    optionally parameterised by `?month=YYYY-MM` (defaults to the current
    Europe/Rome month). `monthly_spendable` is the Recurring Income
    Occurrences due in the month minus the Recurring Cost Occurrences due
    in it, counted by due date whether paid or not;
    `recurring_incomes_total` and `recurring_costs_total` are the
    component totals (their difference is `monthly_spendable`).
    `daily_allowance` divides `monthly_spendable` by the days of the
    month, floored to the cent, and floors at 0 when the month is negative
    (ADR-0012). `spendable_today` is the allowance accrued from the 1st
    through today (or the last day of the month for past/future months)
    minus the Discretionary Expenses dated in that span — sent raw,
    possibly negative, the card renders it as 0 until future accruals
    repay it (issue #63, story 12). `remaining_monthly_spendable` (issue
    #100) is the Monthly Spendable minus the Discretionary Expenses dated
    from the 1st through today (or the month's last day for
    non-current months) — the part of the frame still spendable, sent raw
    and possibly negative."""

    month: str
    monthly_spendable: Decimal
    recurring_incomes_total: Decimal
    recurring_costs_total: Decimal
    daily_allowance: Decimal
    spendable_today: Decimal
    remaining_monthly_spendable: Decimal

    @field_validator(
        "monthly_spendable",
        "recurring_incomes_total",
        "recurring_costs_total",
        "daily_allowance",
        "spendable_today",
        "remaining_monthly_spendable",
    )
    @classmethod
    def _euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


class ImportRow(BaseModel):
    """One row of an import preview (T13): the extracted template fields plus
    the pipeline's verdict. `status` is "ok" (ready to insert), "error" (a
    parse or rule failure, detailed in `error`), or "duplicate" (a row already
    in the database, keyed per ADR-0006); `row` is the file's line number (the
    header is line 1). Fields that failed to parse are null."""

    row: int
    status: Literal["ok", "error", "duplicate"] = "ok"
    type: str | None = None
    date: str | None = None
    amount: Decimal | None = None
    wallet: str | None = None
    source_wallet: str | None = None
    destination_wallet: str | None = None
    category: str | None = None
    description: str | None = None
    latitude: str | None = None
    longitude: str | None = None
    error: str | None = None

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return value.quantize(Decimal("0.01"))


class ImportPreview(BaseModel):
    """The validated extract of an uploaded file (T13): every row with its
    verdict and the counts. Nothing is inserted by this step."""

    rows: list[ImportRow]
    ok_count: int
    error_count: int
    duplicate_count: int


class ImportRowInput(BaseModel):
    """A row the user confirmed for insertion (T13). The fields mirror the
    template's columns as extracted — names, not ids: the backend re-resolves
    names and re-runs every rule before anything is written."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    row: int | None = Field(default=None, ge=1)
    type: Literal["expense", "income", "transfer"]
    amount: Decimal = Field(gt=0, le=_MAX_AMOUNT)
    date: str
    wallet: str | None = None
    source_wallet: str | None = None
    destination_wallet: str | None = None
    category: str | None = None
    description: str | None = Field(default=None, max_length=500)
    latitude: str | None = None
    longitude: str | None = None

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal) -> Decimal:
        """The file's amounts are euros: normalize to cents so duplicate keys
        and the Numeric(12, 2) column agree ("12.501" lands as "12.50")."""
        return value.quantize(Decimal("0.01"))

    @field_validator("date")
    @classmethod
    def _date_is_a_rome_day(cls, value: str) -> str:
        return _valid_rome_day(value)

    @field_validator("latitude")
    @classmethod
    def _latitude_in_range(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not -90 <= Decimal(value) <= 90:
            raise ValueError("latitude must be between -90 and 90")
        return value

    @field_validator("longitude")
    @classmethod
    def _longitude_in_range(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not -180 <= Decimal(value) <= 180:
            raise ValueError("longitude must be between -180 and 180")
        return value

    @model_validator(mode="after")
    def _location_is_a_pair(self) -> "ImportRowInput":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be set together")
        return self


class ImportConfirmRequest(BaseModel):
    """The rows the user confirmed (T13): the subset of the preview they kept.
    The insert is transactional — any invalid row rejects the whole batch."""

    model_config = ConfigDict(extra="forbid")

    rows: list[ImportRowInput]


class ImportRowValidationRequest(BaseModel):
    """One edited Preview row to re-validate during Verification (issue #44):
    `row` carries the row's edited fields (names, not ids); `earlier_rows` the
    draft's rows that precede it in the file — the in-file Duplicate context
    (CONTEXT.md: a row matching an earlier row of the same file is a
    Duplicate), which the endpoint cannot see by itself."""

    model_config = ConfigDict(extra="forbid")

    row: ImportRowInput
    earlier_rows: list[ImportRowInput] = Field(default_factory=list)


class ImportRowValidation(BaseModel):
    """The fresh verdict for one edited row (issue #44). `status` speaks the
    Preview's vocabulary — "ok" (ready in the UI), "duplicate", or "error" —
    and `error` carries the message for an error row."""

    status: Literal["ok", "duplicate", "error"]
    error: str | None = None


class ImportBatchRevalidationRequest(BaseModel):
    """A batch Revalidation (issue #76): the draft's rows plus the target row
    numbers to re-validate, in one call. `rows` is the whole draft in file
    order, with the user's edits applied — the preceding rows are the in-file
    Duplicate context; `targets` names the rows (by their `row` number, the
    file's line number) whose verdicts are wanted."""

    model_config = ConfigDict(extra="forbid")

    rows: list[ImportRowInput]
    targets: list[int]


class ImportRowRevalidation(BaseModel):
    """The fresh verdict for one target row of a batch Revalidation (issue
    #76): `row` echoes the target's row number so the client can map each
    verdict back to its draft row; `status` and `error` speak the Preview's
    vocabulary, exactly like the single-row re-validation."""

    row: int
    status: Literal["ok", "duplicate", "error"]
    error: str | None = None


class TransactionOut(BaseModel):
    """A Transaction as seen through the API. `warning` is the Cash negative-
    Balance indicator (true only right after a write that made a Cash Wallet
    negative); `date` is the calendar day in Europe/Rome. Expense/Income fill
    `wallet_id`; a Transfer fills `source_wallet_id` and `destination_wallet_id`.
    `place_name`/`place_id` are the optional Place reference (ADR-0005).
    `links` are the Recurring links it carries, in order (ADR-0041): empty
    when it carries no link. `is_share` is true on a Transfer the Shared Expense
    form wrote (issue #153, ADR-0040): no screen shows it — a client only
    keeps it to send it back on Undo."""

    id: int
    type: TransactionType
    amount: Decimal
    date: str
    wallet_id: int | None
    source_wallet_id: int | None
    destination_wallet_id: int | None
    category_id: int | None
    links: list[RecurringLinkOut]
    description: str | None
    latitude: str | None
    longitude: str | None
    place_name: str | None
    place_id: str | None
    # The mirrored pair (issue #156, ADR-0039): `origin` on a Transaction
    # the Account recorded on a linked Contact Wallet, `twin` on the
    # Approved mirror of one the other person recorded. `mirror_state` is
    # the other side as the origin's owner may see it — the one fact of
    # another ledger that is exposed: `pending` while it is a Draft,
    # `approved` once it is a Transaction; null on a twin, on every other
    # Transaction and once the Contact link is gone. `change_pending`, on
    # either half, while a correction of it waits for the other Account's
    # Approve (issue #158). `mirror_key` is the pair's key: no screen shows
    # it — a client only keeps it to send it back on Undo, which then
    # restores the pair or the pending mirror.
    mirror_role: MirrorRole | None = None
    mirror_state: MirrorState | None = None
    mirror_key: str | None = None
    is_share: bool = False
    warning: bool
    created_at: datetime

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


# A typed Share (issue #154): euros above zero, to the cent.
_ShareAmount = Annotated[Decimal, Field(gt=0, le=_MAX_AMOUNT, decimal_places=2)]


class SharedExpenseCreate(BaseModel):
    """Save the Shared Expense form when the user paid, split equally
    (issue #153, ADR-0040): the day (Europe/Rome), the euro amount, a
    Description, the Wallet the user paid with, the Category of the user's
    own Share, the Contact Wallets it was also for — in the order the form
    lists them, which is the order the leftover cents follow, the user
    first — and whether the user is included. `wallet_id` is optional here
    so that a missing one is refused by its rule, with a code, like the
    other rules of the form.

    Two more shapes (issue #154). **Typed Shares**: `contact_shares` gives
    one Share per entry of `contact_wallet_ids`, in the same order, and
    `my_share` the user's own; the user is then one of the people exactly
    when `my_share` is given, and `include_me` — the equal split's — is not
    read. That they sum to the amount is the service's rule, with a code.
    **A Contact Wallet paid**: `paid_by_wallet_id` names it, and the form
    asks only for the user's own Share, so `amount` *is* that Share and
    `category_id` its Category; a paying Wallet, other people or typed
    Shares beside it are a malformed request."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    date: str
    amount: Decimal = Field(gt=0, le=_MAX_AMOUNT, decimal_places=2)
    description: str | None = Field(default=None, max_length=500)
    wallet_id: int | None = None
    category_id: int | None = None
    contact_wallet_ids: list[int] = Field(default_factory=list, max_length=100)
    include_me: bool = True
    my_share: _ShareAmount | None = None
    contact_shares: list[_ShareAmount] | None = Field(default=None, max_length=100)
    paid_by_wallet_id: int | None = None

    @field_validator("date")
    @classmethod
    def _date_is_a_rome_day(cls, value: str) -> str:
        return _valid_rome_day(value)

    @field_validator("contact_wallet_ids")
    @classmethod
    def _each_contact_once(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("A Contact Wallet can be ticked only once")
        return value

    @model_validator(mode="after")
    def _one_shape(self) -> "SharedExpenseCreate":
        if self.paid_by_wallet_id is not None:
            if (
                self.wallet_id is not None
                or self.contact_wallet_ids
                or self.my_share is not None
                or self.contact_shares is not None
            ):
                raise ValueError(
                    "When a Contact Wallet paid, only your own Share is asked: "
                    "the amount and its Category"
                )
            return self
        if self.contact_shares is None:
            if self.my_share is not None:
                raise ValueError("my_share is typed beside contact_shares")
        elif len(self.contact_shares) != len(self.contact_wallet_ids):
            raise ValueError("One typed Share for each Contact Wallet")
        return self


class SharedExpenseOut(BaseModel):
    """What Save wrote (issue #153): the ordinary Transactions, the user's
    own Expense first when there is one, then one Transfer per Contact
    Wallet in the form's order. `warning` is the Cash negative-Balance
    indicator of the write, the same the Transaction endpoint gives: true
    when it left the paying Cash Wallet negative; each Transaction carries
    it too."""

    transactions: list[TransactionOut]
    warning: bool


class DraftBundleApprove(BaseModel):
    """Approve a Shared Expense the Assistant wrote, whole (issue #161): the
    paying Wallet and the Category chosen once on its card — absent, the
    lines keep what they carry — or, after a refused one-tap Approve, the
    Shared Expense form's whole payload in place of the lines."""

    model_config = ConfigDict(extra="forbid")

    wallet_id: int | None = None
    category_id: int | None = None
    shared_expense: SharedExpenseCreate | None = None


class TransactionPage(BaseModel):
    """One page of the Transactions list (cursor paging): the page's rows,
    newest first, and the opaque `next_cursor` for the next page — null
    exactly when this is the last page (no further fetch will ever return
    rows). Clients hand `next_cursor` back verbatim; they never parse it."""

    items: list[TransactionOut]
    next_cursor: str | None


class RecurringOccurrenceUpdate(BaseModel):
    """The per-Occurrence skip write (ADR-0026): PUT the Occurrence's date
    with `skipped` true to excuse it (it never enters the Backlog, never
    counts toward Monthly Spendable, and a link can never pay it), false to
    restore it to Unpaid. Shared by Recurring Costs and their Incomes
    mirror (ADR-0011) — the shape has no side-specific field.
    """

    model_config = ConfigDict(extra="forbid")

    skipped: bool


class RecurringOccurrenceOut(BaseModel):
    """One row of the Occurrences section (ADR-0026): a non-Paid Occurrence
    of a Recurring Cost or Recurring Income — its own date (ADR-0024: an
    Occurrence's due date is its own date) and whether the user excused it
    (ADR-0016). Paid history lives in the ledger and never appears here: a
    link already covers it, so there is nothing to skip or un-skip. The
    read lists the rows newest first — the section's one order: the next
    incoming Unpaid one (the live row) on top, then every excused future
    row and the past rows (today first) down to the oldest. Shared by the
    Costs side and its Incomes mirror (ADR-0011).
    """

    date: str
    skipped: bool


class RecurringDefinitionCreate(BaseModel):
    """Create a Recurring Cost or a Recurring Income (issues #56, #60): the
    two resources share one wire shape (ADR-0011, ADR-0033). `interval_value`
    + `interval_unit` are the repetition (every N days, weeks, months, or
    years); `start_date` is an optional Europe/Rome calendar day: left empty
    at creation it is set to the creation day, so every definition always
    carries one (ADR-0024).
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    amount: Decimal = Field(gt=0, le=_MAX_AMOUNT)
    interval_value: int = Field(ge=1)
    interval_unit: IntervalUnit
    start_date: str | None = None

    @field_validator("start_date")
    @classmethod
    def _start_date_is_a_rome_day(cls, value: str | None) -> str | None:
        return _valid_rome_day(value) if value is not None else None

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


class RecurringDefinitionUpdate(BaseModel):
    """Edit a Recurring Cost or a Recurring Income (issues #56, #60). Every
    field is editable — name, amount, interval, start date — and follows the
    TransactionUpdate contract: a field present in the payload is applied; a
    field absent is untouched. `start_date` is the one exception to the
    null-clears rule: an explicit null is rejected, because a definition
    always carries a start date (ADR-0024) — it can be changed, never unset.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=80)
    amount: Decimal | None = Field(default=None, gt=0, le=_MAX_AMOUNT)
    interval_value: int | None = Field(default=None, ge=1)
    interval_unit: IntervalUnit | None = None
    start_date: str | None = None

    @field_validator("start_date")
    @classmethod
    def _start_date_is_a_rome_day(cls, value: str | None) -> str | None:
        return _valid_rome_day(value) if value is not None else None

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal | None) -> Decimal | None:
        return value.quantize(Decimal("0.01")) if value is not None else None

    @model_validator(mode="after")
    def _at_least_one_change(self) -> "RecurringDefinitionUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        return self


class RecurringDefinitionOut(BaseModel):
    """A Recurring Cost or a Recurring Income as seen through the API, with
    its derived state: `next_due_date` is the next Occurrence's own date
    (ADR-0024: its due date) on or after today in Europe/Rome;
    `next_unpaid_occurrence_date` is the next Occurrence a new linked
    Transaction would pay — the oldest Unpaid one's own date (issues #57,
    #61; ADR-0027), what the transaction form's picker shows.
    `backlog_count` is the Backlog (issues #58, #62): Unpaid Occurrences
    whose due date is today or earlier in Europe/Rome — the "N unpaid"
    badge, derived on the fly from the stored pins and skips, never stored.
    Skip controls live per Occurrence (ADR-0026) on the Occurrences read,
    not on the definition. `start_date` is the stored start date — every
    definition carries one (ADR-0024). `frozen` marks whether the
    definition was frozen (ADR-0028); when frozen, `next_due_date` and
    `next_unpaid_occurrence_date` are None and `backlog_count` is 0."""

    id: int
    name: str
    amount: Decimal
    interval_value: int
    interval_unit: IntervalUnit
    start_date: str
    next_due_date: str | None
    next_unpaid_occurrence_date: str | None
    frozen: bool
    freeze_date: str | None
    backlog_count: int
    created_at: datetime

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


class RecurringDefinitionUndoRequest(BaseModel):
    """The full definition row the client kept after a delete, sent back to
    re-insert the very same definition (ADR-0034, the Transaction undo
    pattern of ADR-0031): same id, same fields, same creation time, still
    frozen with its freeze date. The derived fields (next due date, next
    Unpaid Occurrence, Backlog) travel along and are ignored — a frozen
    definition's Timeline generates nothing. The Account is always the
    caller's, never the payload's."""

    id: int
    name: str = Field(min_length=1, max_length=80)
    amount: Decimal = Field(gt=0, le=_MAX_AMOUNT)
    interval_value: int = Field(ge=1)
    interval_unit: IntervalUnit
    start_date: str
    freeze_date: str | None = None
    frozen: bool = True
    next_due_date: str | None = None
    next_unpaid_occurrence_date: str | None = None
    backlog_count: int = 0
    created_at: datetime

    @field_validator("start_date")
    @classmethod
    def _start_date_is_a_rome_day(cls, value: str) -> str:
        return _valid_rome_day(value)

    @field_validator("freeze_date")
    @classmethod
    def _freeze_date_is_a_rome_day(cls, value: str | None) -> str | None:
        return None if value is None else _valid_rome_day(value)


class TransactionDeleteOut(BaseModel):
    """The result of a Transaction delete (US10/ID8): `warning` is the Cash
    negative-Balance indicator, true exactly when the delete left a Cash
    Wallet negative. Reads never carry the indicator — it belongs to writes."""

    warning: bool


class TransactionUndoRequest(BaseModel):
    """The full Transaction payload the client kept after delete, sent back
    to re-insert the very same Transaction — same id, same recurring pin
    (ADR-0031). The server re-inserts with the original id and re-syncs
    the Postgres sequence so future auto-generated ids never collide.

    `place_name`/`place_id` follow the same contract as TransactionCreate.
    `links` are the Transaction's Recurring links as it carried them
    (ADR-0041), each with its original Occurrence pin, restored exactly so
    the undo of a linked Transaction pays the same Occurrences the original
    paid — and fails with a specific message when one of them was already
    paid by another Transaction in the window. `is_share` is the
    mark of a Transfer the Shared Expense form wrote (issue #153), sent
    back as it was received; a client that knows nothing of it restores a
    Transfer typed by hand. `mirror_key` is the key of the mirrored pair
    the Transaction belonged to (issue #158), sent back as received: the
    pair, or the pending mirror, comes back with it; without it the
    Transaction returns as one nobody else sees. A key that is not
    believably the Transaction's own is ignored.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: int
    type: Literal["expense", "income", "transfer"]
    amount: Decimal = Field(gt=0, le=_MAX_AMOUNT)
    date: str
    wallet_id: int | None = None
    source_wallet_id: int | None = None
    destination_wallet_id: int | None = None
    category_id: int | None = None
    links: list[RecurringLinkUndo] = Field(default_factory=list)
    description: str | None = Field(default=None, max_length=500)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)
    place_name: str | None = Field(
        default=None, min_length=1, max_length=_MAX_PLACE_LENGTH
    )
    place_id: str | None = Field(
        default=None, min_length=1, max_length=_MAX_PLACE_LENGTH
    )
    is_share: bool = False
    mirror_key: str | None = Field(default=None, min_length=1, max_length=32)

    @field_validator("date")
    @classmethod
    def _date_is_a_rome_day(cls, value: str) -> str:
        return _valid_rome_day(value)

    @model_validator(mode="after")
    def _location_is_a_pair(self) -> "TransactionUndoRequest":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be set together")
        return self

    @model_validator(mode="after")
    def _fields_match_the_type(self) -> "TransactionUndoRequest":
        if self.type == "transfer":
            if self.wallet_id is not None or self.category_id is not None:
                raise ValueError(
                    "Transfers use source and destination Wallets and never "
                    "carry a Category"
                )
            if self.source_wallet_id is None or self.destination_wallet_id is None:
                raise ValueError("Transfers need source and destination Wallets")
        else:
            if self.wallet_id is None:
                raise ValueError("wallet_id is required for Expense and Income")
            if self.source_wallet_id is not None or self.destination_wallet_id is not None:
                raise ValueError(
                    "source and destination Wallets are only for Transfers"
                )
        return self



class DraftLink(BaseModel):
    """One Recurring definition a Draft Transaction is meant to pay
    (ADR-0041, issue #167), on a write and on a read alike: the `kind` and
    the `definition_id` (a Recurring Cost's or a Recurring Income's, by the
    kind). No Occurrence: the pin is made at Approve time. Unlike a
    Transaction's link entry it states its kind — a Draft may have no type
    yet to tell it, and the two kinds number their definitions apart."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["cost", "income"]
    definition_id: int


class DraftTransactionWrite(BaseModel):
    """Create or patch a Draft Transaction (ADR-0036, issues #122/#123): the
    fields of `TransactionCreate`, every one of them optional — the
    Assistant writes what it understood, and the create rules judge the
    whole at Approve time, never here. What is present must still be
    well-formed (a known type, a positive amount, a Rome day). On PATCH a
    field present is applied even when null (clearing it); absent is
    untouched — the Transaction edit's contract. `links` is the complete
    ordered list of Recurring definitions the Draft is meant to pay: on
    PATCH it replaces the stored list, null or empty clearing it. No
    location fields: the Assistant never sets them."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    type: Literal["expense", "income", "transfer"] | None = None
    amount: Decimal | None = Field(default=None, gt=0, le=_MAX_AMOUNT)
    date: str | None = None
    wallet_id: int | None = None
    source_wallet_id: int | None = None
    destination_wallet_id: int | None = None
    category_id: int | None = None
    links: list[DraftLink] | None = None
    description: str | None = Field(default=None, max_length=500)

    @field_validator("date")
    @classmethod
    def _date_is_a_rome_day(cls, value: str | None) -> str | None:
        return _valid_rome_day(value) if value is not None else None

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal | None) -> Decimal | None:
        return value.quantize(Decimal("0.01")) if value is not None else None


class DraftTransactionOut(BaseModel):
    """A Draft Transaction as seen through the API (ADR-0036): the same
    columns as a Transaction row, each nullable because the Assistant may
    not have caught it, so the pinned Drafts block can mark what is
    missing. `date` is the Europe/Rome calendar day. `links` is the
    ordered list of Recurring definitions it is meant to pay, none of them
    pinned to an Occurrence yet (issue #167)."""

    id: int
    type: TransactionType | None
    amount: Decimal | None
    date: str | None
    wallet_id: int | None
    source_wallet_id: int | None
    destination_wallet_id: int | None
    category_id: int | None
    links: list[DraftLink]
    description: str | None
    # Where the Draft came from (ADR-0039, issue #156). A Draft whose
    # `origin` is `mirror` has no Discard; `purpose` says what Approving
    # does (new, replacement, removal); Drafts sharing a `bundle_key` are
    # Approved together, and `bundle_kind` says what they are about — the
    # lines of a Shared Expense the Assistant wrote, or one mirrored pair —
    # so a client never reads the key itself (issue #152). On a mirrored
    # Draft, `entered_by` is the person who recorded the Transaction, under
    # the name the Account knows them by — never an Account or an email —
    # and `own_wallet_field` names the one Wallet field that is the
    # Account's own to pick: the other is its Contact Wallet for that
    # person.
    origin: DraftOrigin = DraftOrigin.ASSISTANT
    purpose: DraftPurpose = DraftPurpose.NEW
    bundle_key: str | None = None
    bundle_kind: BundleKind | None = None
    entered_by: str | None = None
    own_wallet_field: MirrorWalletField | None = None
    created_at: datetime

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal | None) -> Decimal | None:
        return value.quantize(Decimal("0.01")) if value is not None else None
