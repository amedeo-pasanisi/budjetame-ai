from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.assistant_seam import Message as AssistantMessage
from app.models import (
    AssistantProvider,
    CategoryType,
    DraftOrigin,
    DraftPurpose,
    MirrorRole,
    IntervalUnit,
    TransactionType,
    WalletType,
)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)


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
    new_password: str = Field(min_length=8)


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


class WalletGroupOut(BaseModel):
    """A Group the person behind a Contact Wallet is in (issue #140)."""

    id: int
    name: str


class WalletOut(BaseModel):
    """A Wallet as seen through the API, with its derived balance (ADR-0001)
    and its freeze state (ADR-0002). The default wallet list hides frozen
    Wallets; `?include_frozen=true` returns them with `frozen: true` so the
    history screen can reach their Transactions. `groups` are the Groups
    the Wallet stands for a Member in (ADR-0038), among those the Account
    is in itself: empty for every Wallet that is nobody's Member."""

    id: int
    name: str
    type: WalletType
    balance: Decimal
    frozen: bool
    created_at: datetime
    groups: list[WalletGroupOut] = []

    @field_validator("balance")
    @classmethod
    def _balance_in_euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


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


class GroupCreate(BaseModel):
    """Create a Group (issue #139). The creator becomes its first Member,
    claimed by their Account, under `member_name`: an Account has no name of
    its own, and its email is never shown to another Account (ADR-0037)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    member_name: str = Field(min_length=1, max_length=80)


class GroupUpdate(BaseModel):
    """Rename a Group (issue #138): its name is all a Group has of its own,
    and any Account in it may change it."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)


class MemberAdd(BaseModel):
    """Add a Member (ADR-0038): by picking one of the caller's Contact
    Wallets (`wallet_id`, the Member takes the Wallet's name) or by typing a
    `name`, which creates the Contact Wallet at once. Exactly one of the
    two."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    wallet_id: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def _one_way_in(self) -> "MemberAdd":
        if (self.wallet_id is None) == (self.name is None):
            raise ValueError("Pick a Contact Wallet or type a name, not both")
        return self


class MemberUpdate(BaseModel):
    """Rename a Member. Only the name in the Group changes: the Contact
    Wallet each Account holds for the Member is never renamed silently."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)


class MemberOut(BaseModel):
    """A Member as every Account in the Group sees it (ADR-0037): its name,
    its position in the Member order and whether an Account claimed it —
    never that Account's email or id. `is_me` and `wallet_id` are the
    caller's own facts: whether the caller is the claimer, and which of the
    caller's Contact Wallets stands for the Member (none for the caller's
    own Member, and none while the Member is unresolved for the caller).
    `match_wallet_id` is the question of an unresolved Member (issue #140):
    the caller's active Contact Wallet with the Member's name, to be
    confirmed as the same person or not — null when the Member is resolved,
    and when the name is held by a Wallet that cannot stand for it, so only
    another Wallet name can be typed. `wallet_balance` is the Balance of
    that Contact Wallet in the caller's own ledger (issue #144): what is
    really outstanding between the two, across every Group and outside
    them (ADR-0038) — null where `wallet_id` is. Nobody else's Balance is
    ever sent."""

    id: int
    name: str
    position: int
    claimed: bool
    is_me: bool
    wallet_id: int | None
    match_wallet_id: int | None = None
    wallet_balance: Decimal | None = None

    @field_validator("wallet_balance")
    @classmethod
    def _balance_in_euros(cls, value: Decimal | None) -> Decimal | None:
        return None if value is None else value.quantize(Decimal("0.01"))


class GroupSummaryOut(BaseModel):
    """A row of the Groups section on the Wallets screen."""

    id: int
    name: str
    member_count: int


class ShareOut(BaseModel):
    """One Member's Share of a Shared Expense, exact to the cent."""

    member_id: int
    amount: Decimal

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


class SideOut(BaseModel):
    """One Member's side of a Shared Expense (issue #144): whether that
    Member's ledger has caught up with it. `pending`: the Account has not
    Approved it, or a correction, yet; `approved`: its Transactions stand;
    `not_concerned`: the Member neither paid nor has a Share; `unclaimed`:
    no Account claimed the Member, so there is no ledger to reach. The one
    word is all an Account learns about another Account's ledger
    (ADR-0037)."""

    member_id: int
    state: Literal["pending", "approved", "not_concerned", "unclaimed"]


class TallyOut(BaseModel):
    """One pair's Group Tally (issue #144, ADR-0038): what `member_id` paid
    for `other_member_id`'s Shares in this Group minus the reverse — above
    zero when the first paid more for the second. What the Group generated
    between the two, never what is outstanding: a repayment enters no
    Group and does not move it."""

    member_id: int
    other_member_id: int
    amount: Decimal

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


class SharedExpenseOut(BaseModel):
    """A Shared Expense as every Account in the Group sees it (issue #141):
    its day, amount and Description, the Member who paid, each Share in
    Member order, and the Members who entered and last changed it — Members,
    never Accounts (ADR-0037); null once that Member was removed. `sides`
    has one entry per Member of the Group, in Member order (issue #144)."""

    id: int
    date: str
    amount: Decimal
    description: str
    payer_member_id: int
    entered_by_member_id: int | None
    changed_by_member_id: int | None
    shares: list[ShareOut]
    sides: list[SideOut] = []

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


class GroupOut(BaseModel):
    """A Group's page: its name, its Members in Member order, the token of
    its invitation link (issue #140) — every Account in the Group may read,
    send and revoke it — its Shared Expenses, newest day first (issue
    #141), and its Group Tally: one entry for every pair of Members, the
    earlier in Member order first (issue #144)."""

    id: int
    name: str
    invitation_token: str
    members: list[MemberOut]
    shared_expenses: list[SharedExpenseOut] = []
    tally: list[TallyOut] = []


class InvitationMemberOut(BaseModel):
    """An unclaimed Member, as the join step offers it: its name only."""

    id: int
    name: str


class InvitationOut(BaseModel):
    """What an invitation link shows before joining (issue #140): the
    Group's name and the names nobody claimed yet, and nothing else — no
    claimed Member, no id of the Group. `joined_group_id` is the caller's
    own fact: the Group's id when the caller is already in it."""

    group_name: str
    unclaimed_members: list[InvitationMemberOut]
    joined_group_id: int | None


class InvitationJoin(BaseModel):
    """Join a Group through its link: claim an unclaimed Member
    (`member_id`) or add oneself under a typed `name` — an Account has no
    name of its own (ADR-0037). Exactly one of the two."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    member_id: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def _one_way_in(self) -> "InvitationJoin":
        if (self.member_id is None) == (self.name is None):
            raise ValueError("Claim a Member or type your name, not both")
        return self


class MemberLinkResolve(BaseModel):
    """Answer "same person?" for an unresolved Member (ADR-0038): link one
    of the caller's Contact Wallets (`wallet_id`, the same person) or type
    the `name` of a new Contact Wallet (someone else). Exactly one."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    wallet_id: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def _one_answer(self) -> "MemberLinkResolve":
        if (self.wallet_id is None) == (self.name is None):
            raise ValueError("Link a Contact Wallet or type a Wallet name, not both")
        return self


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


class TransactionCreate(BaseModel):
    """Record an Expense, Income, or Transfer. Date is the calendar day in
    Europe/Rome ("YYYY-MM-DD"); the backend stores it as a UTC timestamp.
    Expense/Income use `wallet_id` (plus an optional matching `category_id`); a
    Transfer uses `source_wallet_id` and `destination_wallet_id` instead and
    never carries a Category (spec decision #6). `place_name`/`place_id` are
    the optional Place reference, carried alongside the coordinates (ADR-0005).
    `recurring_cost_id` is the optional Recurring Cost link (issue #57): an
    Expense — or a Transfer whose destination is a Contact Wallet (ADR-0027)
    — may carry it; the link pays the cost's oldest Unpaid Occurrence at
    link time, pinned on the row. A Transfer's pair-and-direction rule is
    enforced in the service, which can see the Wallet types the schema
    cannot; the schema only rejects the kind-lock an Expense or Income
    violates.
    `recurring_income_id` is the optional Recurring Income link (issue #61):
    an Income — or a Transfer whose source is a Contact Wallet (ADR-0027) —
    may carry it; the link pays the income's oldest Unpaid Occurrence at
    link time, pinned on the row. A Transaction is one type, so the two
    links can never coexist: at most one link per Transaction."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    type: Literal["expense", "income", "transfer"]
    amount: Decimal = Field(gt=0, le=_MAX_AMOUNT)
    date: str
    wallet_id: int | None = None
    source_wallet_id: int | None = None
    destination_wallet_id: int | None = None
    category_id: int | None = None
    recurring_cost_id: int | None = None
    recurring_income_id: int | None = None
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
            # The recurring links are NOT rejected here: a Transfer whose
            # legs are one own Wallet and one Contact Wallet may carry the
            # matching-direction one (ADR-0027), and only the service can
            # see the Wallet types. The pair-and-direction rule lives in the
            # service's `_check_create_rules`.
            if self.source_wallet_id is None or self.destination_wallet_id is None:
                raise ValueError("Transfers need source and destination Wallets")
        else:
            if self.wallet_id is None:
                raise ValueError("wallet_id is required for Expense and Income")
            if self.source_wallet_id is not None or self.destination_wallet_id is not None:
                raise ValueError(
                    "source and destination Wallets are only for Transfers"
                )
            if self.type == "income" and self.recurring_cost_id is not None:
                raise ValueError("Only Expenses can be linked to a Recurring Cost")
            if self.type == "expense" and self.recurring_income_id is not None:
                raise ValueError("Only Incomes can be linked to a Recurring Income")
        return self


def _to_the_cent(value: Decimal) -> Decimal:
    if value != value.quantize(Decimal("0.01")):
        raise ValueError("An amount has at most two decimals")
    return value.quantize(Decimal("0.01"))


class ShareWrite(BaseModel):
    """One Member's typed Share of a Shared Expense (issue #142). A Member
    it was not for is left out: a Share is never zero."""

    model_config = ConfigDict(extra="forbid")

    member_id: int
    amount: Decimal = Field(gt=0, le=_MAX_AMOUNT)

    @field_validator("amount")
    @classmethod
    def _amount_to_the_cent(cls, value: Decimal) -> Decimal:
        return _to_the_cent(value)


class SharedExpenseCreate(BaseModel):
    """Enter a Shared Expense (issues #141, #142): the day (Europe/Rome),
    the euro amount, a Description, the Member who paid — any Member of the
    Group — and the Members it was for, the payer in or out. Exactly one of
    `member_ids` (an equal split among them) and `shares` (each Member's
    Share typed by hand; the service refuses them unless they sum to the
    amount). `wallet_id` and `category_id` are the author's own side when
    the author is the payer: the Wallet the money left and the Category of
    the author's own Share (ADR-0039). They travel to nobody else, and are
    not used when someone else paid: then the author too gets a Draft."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    date: str
    amount: Decimal = Field(gt=0, le=_MAX_AMOUNT)
    description: str = Field(min_length=1, max_length=500)
    payer_member_id: int
    member_ids: list[int] | None = Field(default=None, min_length=1)
    shares: list[ShareWrite] | None = Field(default=None, min_length=1)
    wallet_id: int | None = None
    category_id: int | None = None

    @field_validator("date")
    @classmethod
    def _date_is_a_rome_day(cls, value: str) -> str:
        return _valid_rome_day(value)

    @field_validator("amount")
    @classmethod
    def _amount_to_the_cent(cls, value: Decimal) -> Decimal:
        return _to_the_cent(value)

    @model_validator(mode="after")
    def _one_way_to_split(self) -> "SharedExpenseCreate":
        if (self.member_ids is None) == (self.shares is None):
            raise ValueError("Send either member_ids or shares")
        ids = (
            self.member_ids
            if self.member_ids is not None
            else [share.member_id for share in self.shares or []]
        )
        if len(set(ids)) != len(ids):
            raise ValueError("A Member has one Share")
        return self


class TransactionUpdate(BaseModel):
    """Edit an Expense, Income, or Transfer. Type and Wallets cannot change; a
    field present in the payload is applied even when null (clearing it); a
    field absent is untouched. Transfers never carry a Category — the service
    rejects a `category_id` on them. A `place_name`/`place_id` present in the
    payload replaces the Place reference; null clears it (ADR-0005).
    `recurring_cost_id` follows the same contract (issue #57): present with a
    value, it links (or relinks) the Expense, paying the cost's oldest Unpaid
    Occurrence at that moment; present as null, it unlinks, freeing the
    Occurrence; absent, the stored pin is untouched — a date edit never
    reassigns it. The service rejects it on Income; on a Transfer it applies
    the pair-and-direction rule (ADR-0027) — allowed only toward a Contact
    Wallet, unlinking always allowed.
    `recurring_income_id` mirrors it (issue #61): the same contract on
    Incomes only — the service rejects it on Expense; on a Transfer it
    applies the pair-and-direction rule (ADR-0027) — allowed only from a
    Contact Wallet, unlinking always allowed."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    amount: Decimal | None = Field(default=None, gt=0, le=_MAX_AMOUNT)
    date: str | None = None
    category_id: int | None = None
    recurring_cost_id: int | None = None
    recurring_income_id: int | None = None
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
    `recurring_cost_id` is the optional Recurring Cost link (issue #57);
    `recurring_income_id` is the optional Recurring Income link (issue #61);
    `occurrence_date` is the Occurrence (its own date) the link paid at link
    time — stored, never recomputed. All three are null when the Transaction
    carries no link."""

    id: int
    type: TransactionType
    amount: Decimal
    date: str
    wallet_id: int | None
    source_wallet_id: int | None
    destination_wallet_id: int | None
    category_id: int | None
    recurring_cost_id: int | None
    recurring_income_id: int | None
    occurrence_date: str | None
    description: str | None
    latitude: str | None
    longitude: str | None
    place_name: str | None
    place_id: str | None
    # The Shared Expense the Transaction came from (issue #141), or null.
    shared_expense_id: int | None = None
    # True while that Shared Expense fixes the Transaction's amount and
    # date and keeps it in the ledger (issue #143): for as long as the
    # Account is in its Group.
    locked_by_shared_expense: bool = False
    # The mirrored pair (issue #146): `origin` for a Transaction recorded by
    # hand that was proposed to the other Account, `twin` for the Approved
    # mirror of theirs. `mirror_state` is the other side as the origin's
    # owner may see it, the one fact of another ledger that is exposed
    # (ADR-0037): `pending` while it is a Draft, `approved` once it is a
    # Transaction; null on a twin. On either half it is `change_pending`
    # while a change of amount or date made here waits for the other
    # Account's Approve (issue #147). `mirror_key` is the pair's opaque
    # key, which the client sends back when it undoes a deletion so that
    # the pair or the pending mirror is restored.
    mirror_role: MirrorRole | None = None
    mirror_state: Literal["pending", "approved", "change_pending"] | None = None
    mirror_key: str | None = None
    warning: bool
    created_at: datetime

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))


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
    `occurrence_date` is the original Occurrence pin, restored exactly so
    the undo of a linked Transaction pays the same Occurrence the original
    paid — and fails with a specific message when that Occurrence was
    already paid by another Transaction in the window.

    `mirror_key` is the key of the mirrored pair the deleted Transaction
    carried (issue #147): with it the undo restores the pair, or proposes
    the mirror again.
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
    recurring_cost_id: int | None = None
    recurring_income_id: int | None = None
    occurrence_date: str | None = None
    description: str | None = Field(default=None, max_length=500)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)
    place_name: str | None = Field(
        default=None, min_length=1, max_length=_MAX_PLACE_LENGTH
    )
    place_id: str | None = Field(
        default=None, min_length=1, max_length=_MAX_PLACE_LENGTH
    )
    mirror_key: str | None = Field(default=None, min_length=1, max_length=32)

    @field_validator("date")
    @classmethod
    def _date_is_a_rome_day(cls, value: str) -> str:
        return _valid_rome_day(value)

    @field_validator("occurrence_date")
    @classmethod
    def _occurrence_date_is_a_rome_day(cls, value: str | None) -> str | None:
        if value is None:
            return None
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
            if self.type == "income" and self.recurring_cost_id is not None:
                raise ValueError("Only Expenses can be linked to a Recurring Cost")
            if self.type == "expense" and self.recurring_income_id is not None:
                raise ValueError("Only Incomes can be linked to a Recurring Income")
        return self



class DraftTransactionWrite(BaseModel):
    """Create or patch a Draft Transaction (ADR-0036, issues #122/#123): the
    fields of `TransactionCreate`, every one of them optional — the
    Assistant writes what it understood, and the create rules judge the
    whole at Approve time, never here. What is present must still be
    well-formed (a known type, a positive amount, a Rome day). On PATCH a
    field present is applied even when null (clearing it); absent is
    untouched — the Transaction edit's contract. No location fields: the
    Assistant never sets them."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    type: Literal["expense", "income", "transfer"] | None = None
    amount: Decimal | None = Field(default=None, gt=0, le=_MAX_AMOUNT)
    date: str | None = None
    wallet_id: int | None = None
    source_wallet_id: int | None = None
    destination_wallet_id: int | None = None
    category_id: int | None = None
    recurring_cost_id: int | None = None
    recurring_income_id: int | None = None
    description: str | None = Field(default=None, max_length=500)

    @field_validator("date")
    @classmethod
    def _date_is_a_rome_day(cls, value: str | None) -> str | None:
        return _valid_rome_day(value) if value is not None else None

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal | None) -> Decimal | None:
        return value.quantize(Decimal("0.01")) if value is not None else None


class DraftBundleApprove(BaseModel):
    """Approve the Drafts of one bundle whole (issue #142, ADR-0039): the
    bundle's key, the paying Wallet — the Wallet of the payer's own Expense
    and the source of every Transfer — and the Category of its Expense
    lines, each chosen once. A bundle with no line of the payer's own
    needs no Wallet."""

    model_config = ConfigDict(extra="forbid")

    bundle_key: str = Field(min_length=1, max_length=64)
    wallet_id: int | None = None
    category_id: int | None = None


class DraftTransactionOut(BaseModel):
    """A Draft Transaction as seen through the API (ADR-0036): the same
    columns as a Transaction row, each nullable because the Assistant may
    not have caught it, so the pinned Drafts block can mark what is
    missing. `date` is the Europe/Rome calendar day."""

    id: int
    type: TransactionType | None
    amount: Decimal | None
    date: str | None
    wallet_id: int | None
    source_wallet_id: int | None
    destination_wallet_id: int | None
    category_id: int | None
    recurring_cost_id: int | None
    recurring_income_id: int | None
    description: str | None
    # Where the Draft came from (ADR-0039, issue #141). A Draft whose
    # `origin` is not the Assistant has no Discard; the Drafts of one
    # `bundle_key` are Approved together; `purpose` says what Approving
    # does (new, replacement, removal). `group_id`, `group_name` and
    # `entered_by` — the name of the Member who entered the Shared Expense,
    # never an Account — say whom to talk to. `contact_member_id` and
    # `contact_name` are the Member whose Contact Wallet the line touches
    # (issue #142): null on a line of a Shared Expense is the payer's own
    # Expense, whose Wallet is chosen at Approve like a Transfer's source.
    origin: DraftOrigin = DraftOrigin.ASSISTANT
    shared_expense_id: int | None = None
    bundle_key: str | None = None
    purpose: DraftPurpose | None = None
    group_id: int | None = None
    group_name: str | None = None
    entered_by: str | None = None
    # The name of the Member who last changed the Shared Expense (issue
    # #143): whom to talk to about a replacement or a removal.
    changed_by: str | None = None
    # On a Draft that mirrors a Transaction another Account recorded (issue
    # #146, origin `mirror`): `entered_by` is that person as the Account
    # knows them, and this names the one Wallet field that is the Account's
    # own to pick — the other is its Contact Wallet for that person. A
    # replacement or a removal of a mirrored Transaction (issue #147) is
    # the Account's own Transaction as it would become: nothing to pick.
    own_wallet_field: Literal["source_wallet_id", "destination_wallet_id"] | None = None
    contact_member_id: int | None = None
    contact_name: str | None = None
    created_at: datetime

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal | None) -> Decimal | None:
        return value.quantize(Decimal("0.01")) if value is not None else None


class DraftSharedExpenseWrite(BaseModel):
    """Correct a Draft Shared Expense (issue #149): the fields of
    `SharedExpenseCreate` plus the Group, every one optional. A field
    present is applied even when null (clearing it); absent is untouched.
    `shares` types each Member's Share, `member_ids` splits equally among
    them, and a null `member_ids` is the default again: everyone in the
    Group. The Shared Expense rules judge the whole at Approve, never
    here."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    group_id: int | None = None
    date: str | None = None
    amount: Decimal | None = Field(default=None, gt=0, le=_MAX_AMOUNT)
    description: str | None = Field(default=None, max_length=500)
    payer_member_id: int | None = None
    member_ids: list[int] | None = None
    shares: list[ShareWrite] | None = Field(default=None, min_length=1)
    wallet_id: int | None = None
    category_id: int | None = None

    @field_validator("date")
    @classmethod
    def _date_is_a_rome_day(cls, value: str | None) -> str | None:
        return _valid_rome_day(value) if value is not None else None

    @field_validator("amount")
    @classmethod
    def _amount_to_the_cent(cls, value: Decimal | None) -> Decimal | None:
        return _to_the_cent(value) if value is not None else None

    @model_validator(mode="after")
    def _one_way_to_split(self) -> "DraftSharedExpenseWrite":
        if self.member_ids is not None and self.shares is not None:
            raise ValueError("Send either member_ids or shares")
        ids = (
            self.member_ids
            if self.member_ids is not None
            else [share.member_id for share in self.shares or []]
        )
        if len(set(ids)) != len(ids):
            raise ValueError("A Member has one Share")
        return self


class DraftSharedExpenseApprove(SharedExpenseCreate):
    """What the Shared Expense form sends back to Approve a Draft Shared
    Expense it opened (issue #149): the whole of `SharedExpenseCreate`, and
    the Group — a Draft may not have caught it. Used in place of the
    Draft's own fields."""

    group_id: int


class DraftSharedExpenseOut(BaseModel):
    """A Draft Shared Expense as its author sees it (issue #149): the
    fields of a Shared Expense, each nullable because the Assistant may not
    have caught it, with the names the pinned block shows. `member_ids`
    null is the default — everyone in the Group, equally; `shares` is set
    only when each Share was typed. `wallet_id` and `category_id` are the
    author's own side. Only Member names, never an Account (ADR-0037)."""

    id: int
    group_id: int | None
    group_name: str | None
    date: str | None
    amount: Decimal | None
    description: str | None
    payer_member_id: int | None
    payer_name: str | None
    member_ids: list[int] | None
    member_names: list[str] | None
    shares: list[ShareOut] | None
    wallet_id: int | None
    category_id: int | None
    created_at: datetime

    @field_validator("amount")
    @classmethod
    def _amount_in_euros(cls, value: Decimal | None) -> Decimal | None:
        return value.quantize(Decimal("0.01")) if value is not None else None
