import enum
from datetime import date, datetime

# The Transaction and DraftTransaction classes have a column named `date`;
# a calendar-day annotation in those bodies uses this alias so the class
# body doesn't shadow the import.
OccurrenceDate = date
from decimal import Decimal
from typing import Literal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    false,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class WalletType(str, enum.Enum):
    """The four kinds of money-holder in the system."""

    CHECKING = "checking"
    CREDIT_CARD = "credit_card"
    CASH = "cash"
    CONTACT = "contact"


class TransactionType(str, enum.Enum):
    """The discriminator of the single Transaction entity."""

    EXPENSE = "expense"
    INCOME = "income"
    OPENING_BALANCE = "opening_balance"
    TRANSFER = "transfer"


class CategoryType(str, enum.Enum):
    """A Category groups Transactions of one type only."""

    EXPENSE = "expense"
    INCOME = "income"


class IntervalUnit(str, enum.Enum):
    """The unit of a Recurring definition's interval (every N units) —
    shared by Recurring Costs and Recurring Incomes (ADR-0011)."""

    DAYS = "days"
    WEEKS = "weeks"
    MONTHS = "months"
    YEARS = "years"


class AssistantProvider(str, enum.Enum):
    """The fixed list of LLM providers an Account's Assistant may run on
    (ADR-0035): never a user-entered endpoint."""

    ANTHROPIC = "anthropic"
    OPENROUTER = "openrouter"
    GEMINI = "gemini"


class DraftOrigin(str, enum.Enum):
    """Who produced a Draft Transaction (ADR-0036, ADR-0039): the Account's
    own Assistant, or mirroring — a Transaction another Account recorded on
    its linked Contact Wallet (ADR-0040). Only an Assistant Draft can be
    Discarded."""

    ASSISTANT = "assistant"
    MIRROR = "mirror"


class DraftPurpose(str, enum.Enum):
    """What Approving a Draft does to the ledger (ADR-0039): add a
    Transaction, or — proposed by the other Account's correction of an
    Approved mirror (issue #158) — replace or remove the one it has."""

    NEW = "new"
    REPLACEMENT = "replacement"
    REMOVAL = "removal"


class MirrorRole(str, enum.Enum):
    """Which half of a mirrored pair a Transaction is (ADR-0039): the one
    its Account recorded, or the Approved mirror of it in the other
    Account's ledger — the twin, which is never mirrored back."""

    ORIGIN = "origin"
    TWIN = "twin"


# The purposes of a mirrored Draft that change a Transaction the Account
# already has rather than add one (issue #158).
DRAFT_CHANGE_PURPOSES = (DraftPurpose.REPLACEMENT.value, DraftPurpose.REMOVAL.value)
# What the other side of a mirrored Transaction looks like to the Account
# that holds it: the one fact of another ledger it may see (CONTEXT.md).
# `change_pending` — on either half — while a change it made waits for the
# other Account's Approve (issue #158).
MirrorState = Literal["pending", "approved", "change_pending"]
# The two Wallet fields of a mirrored Draft: one is the receiver's Contact
# Wallet for the other person, the other its own Wallet to pick.
MirrorWalletField = Literal["source_wallet_id", "destination_wallet_id"]


class Account(Base):
    """A person's login identity and personal data space (ADR-0020): created
    by email+password registration or by a first Google sign-in (issue #81,
    nullable password_hash). Every other table scopes to it.

    Stores the display Locale (`en` or `it`), auto-detected from the browser
    on first load and changeable in Settings. Wire formats, Export, and Backup
    stay US-canonical regardless of locale (issue #114).

    Carries the Assistant Settings (ADR-0035, issue #126): the provider, the
    model id and the Assistant Key encrypted with AES-GCM under the server's
    `assistant_key_secret`. The three are set and removed together; the key
    is write-only — never in an API response, a Backup, an Export or a log.

    `email_proven` says whether the email's owner ever showed up (a Google
    sign-in, or the link of a reset email): registration takes the email on
    trust (ADR-0021, amended). `session_epoch` is the epoch its session
    tokens must carry; raising it signs every open session out.
    """

    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_proven: Mapped[bool] = mapped_column(default=False, server_default=false())
    session_epoch: Mapped[int] = mapped_column(default=0, server_default="0")
    language: Mapped[str] = mapped_column(String(5), default="en")
    assistant_provider: Mapped[str | None] = mapped_column(String(20), nullable=True)
    assistant_model: Mapped[str | None] = mapped_column(Text, nullable=True)
    # base64(nonce || AES-GCM ciphertext) of the Assistant Key, or NULL.
    assistant_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PasswordResetToken(Base):
    """One issued password-reset link (issue #83): only the sha256 of the raw
    token is stored, expiry is enforced at use, and consuming the token
    deletes the row — single-use by construction."""

    __tablename__ = "password_reset_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Wallet(Base):
    """A money-holder of one of four types. Its balance is never stored (ADR-0001)."""

    __tablename__ = "wallets"
    __table_args__ = (
        # Names are unique per Account, case-insensitively.
        Index(
            "uq_wallets_account_name_lower",
            "account_id",
            text("lower(name)"),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    type: Mapped[str] = mapped_column(String(20))
    # A frozen (deleted) Wallet is hidden from the UI but stays in the database;
    # every write against it or its Transactions is rejected (ADR-0002).
    frozen: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Transaction(Base):
    """A dated money movement on a Wallet, discriminated by `type`.

    Balances are the sum of these rows (ADR-0001); the table is extended in later
    tickets (expense/income, transfers, location).
    """

    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    # Expense/Income/Opening Balance reference a single Wallet; a Transfer
    # references Source and Destination Wallets instead (spec decision #6).
    wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="CASCADE"), index=True
    )
    source_wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="CASCADE"), index=True
    )
    destination_wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    type: Mapped[str] = mapped_column(String(20))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    description: Mapped[str | None] = mapped_column(Text)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    # An optional Place reference (ADR-0005): the name from a name-search pick
    # plus the provider's opaque reference id (e.g. a Google place_id). Written
    # and cleared together; never without coordinates (frontend invariant).
    place_name: Mapped[str | None] = mapped_column(Text)
    place_id: Mapped[str | None] = mapped_column(Text)
    # The mirrored pair this Transaction belongs to (issue #156, ADR-0039):
    # a key its two halves share, each in its own Account's ledger. The one
    # an Account recorded on its linked Contact Wallet gets it when its
    # mirror is proposed (`origin`); the other Account's Approve gives the
    # same key to the Transaction it creates (`twin`). A Transaction with a
    # key is never proposed again, which is what keeps a twin from being
    # mirrored back. It is a value, not a reference: deleting one half
    # leaves the other half's key in place.
    mirror_key: Mapped[str | None] = mapped_column(String(32), index=True)
    mirror_role: Mapped[str | None] = mapped_column(String(10))
    # The Contact link the pair runs over. ON DELETE SET NULL: once the
    # link is gone — cut by either side, a Contact Wallet or an Account
    # deleted, a Restore — the Transaction stays as an ordinary one and
    # nothing of the other side is shown or proposed for it any more
    # (ADR-0040). A later link between the same two people is a new one.
    mirror_link_id: Mapped[int | None] = mapped_column(
        ForeignKey("contact_links.id", ondelete="SET NULL"), index=True
    )
    # True on a Transfer the Shared Expense form wrote: a contact's Share
    # (issue #153, ADR-0040). A Shared Expense is not stored and the ledger
    # shows no difference from a Transfer typed by hand; the mark is read
    # only by mirroring, which proposes a Share to the other Account as an
    # Expense and not as money received. It is in no Export and no Backup,
    # so a Restore brings every Transfer back as one typed by hand.
    is_share: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # The Recurring links of the Transaction (issue #164, ADR-0041), oldest
    # first. They are rows of their own and go with the Transaction: the
    # database cascades the delete, and a link taken out of the list is
    # deleted, which frees its Occurrence.
    links: Mapped[list["RecurringLink"]] = relationship(
        order_by="RecurringLink.id",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )

    @property
    def in_live_pair(self) -> bool:
        """Whether this Transaction is still a half of a mirrored pair: it
        has a key and the link the pair runs over is still there (issues
        #156, #158). Once the link is gone it keeps its key — so it is
        never mirrored anew — but is an ordinary Transaction again."""
        return self.mirror_key is not None and self.mirror_link_id is not None


class RecurringLink(Base):
    """One Recurring link (ADR-0041, issue #164): a Transaction paying one
    Occurrence of a Recurring Cost or of a Recurring Income. Exactly one of
    the two definition columns is set (the CHECK enforces it, as on
    RecurringSkip). An Expense, or a Transfer whose destination is a
    Contact Wallet, links a Recurring Cost; an Income, or a Transfer whose
    source is a Contact Wallet, a Recurring Income (ADR-0027).

    `occurrence_date` is the pin: the paid Occurrence's own date — the
    oldest Unpaid one at link time (ADR-0010) — stored and never
    recomputed, so a later edit to the Transaction's date does not reassign
    it and editing the definition leaves already-Paid Occurrences as they
    were. It is nullable only for what the old Transaction columns let in:
    an Undo or a Restore naming a definition and no date. Such a link pays
    no Occurrence, yet still keeps its Expense from being Discretionary.

    An Occurrence is paid by at most one link: one partial unique index
    per kind on (definition, Occurrence date). Removing the row frees the
    Occurrence. It goes with its Transaction and with its definition (ON
    DELETE CASCADE), the Transaction surviving the latter as an ordinary
    one.
    """

    __tablename__ = "recurring_links"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(recurring_cost_id, recurring_income_id) = 1",
            name="ck_recurring_links_one_definition",
        ),
        Index(
            "uq_recurring_links_cost_occurrence",
            "recurring_cost_id",
            "occurrence_date",
            unique=True,
            postgresql_where=text("recurring_cost_id IS NOT NULL"),
        ),
        Index(
            "uq_recurring_links_income_occurrence",
            "recurring_income_id",
            "occurrence_date",
            unique=True,
            postgresql_where=text("recurring_income_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), index=True
    )
    recurring_cost_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_costs.id", ondelete="CASCADE")
    )
    recurring_income_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_incomes.id", ondelete="CASCADE")
    )
    occurrence_date: Mapped[date | None] = mapped_column(Date)


class RecurringSkip(Base):
    """One skipped Occurrence of a Recurring Cost or Recurring Income
    (ADR-0016): the user marked the Occurrence as not applying, so it never
    enters the Backlog, never counts toward Monthly Spendable, and a link
    can never pay it — un-skipping comes first. `occurrence_date` is the
    skipped Occurrence's own date at skip time; its effective period under
    the definition's current interval unit — the date for day/week
    intervals, (year, month) for months, the year for years
    (app.recurrence.period_of) — is what travels with the Occurrence when
    the definition is edited: a skipped month becomes its year when the
    interval turns yearly, a skipped year becomes its month when it turns
    monthly, and a period holding no Occurrence lies dormant. Exactly one
    of the two definition FKs is set (the CHECK enforces it, as on RecurringLink); deleting a definition cascades its skips
    away (ON DELETE CASCADE). Un-skipping deletes the row.
    """

    __tablename__ = "recurring_skips"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(recurring_cost_id, recurring_income_id) = 1",
            name="ck_recurring_skips_one_definition",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    recurring_cost_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_costs.id", ondelete="CASCADE"), index=True
    )
    recurring_income_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_incomes.id", ondelete="CASCADE"), index=True
    )
    occurrence_date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Category(Base):
    """A user-defined label grouping Transactions of one type.

    Names are unique per (Account, Type), case-insensitively: an expense "Food"
    and an income "Food" can coexist. Deleting a Category nulls the Category on
    its Transactions (they become "Uncategorized"); Transactions are never deleted.
    """

    __tablename__ = "categories"
    __table_args__ = (
        Index(
            "uq_categories_account_name_type_lower",
            "account_id",
            "type",
            text("lower(name)"),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    type: Mapped[str] = mapped_column(String(20))
    icon: Mapped[str | None] = mapped_column(String(16))
    color: Mapped[str] = mapped_column(String(7))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class RecurringCost(Base):
    """A definition of a cost expected to repeat at a fixed interval (ADR-0010).

    Occurrences are derived, never stored: start date + k×interval, clamped
    for short months (app.recurrence). An Occurrence's due date is its own
    date — the due-date override is gone (ADR-0024). Every definition
    carries a start date: left empty at creation it is set to the creation
    day. Freezing replaces the old hard delete: a frozen definition keeps
    its links, becomes read-only, and stops generating Occurrences
    (ADR-0028). Unfreezing restores it to active.
    """

    __tablename__ = "recurring_costs"
    __table_args__ = (
        # Names are unique per Account, case-insensitively.
        Index(
            "uq_recurring_costs_account_name_lower",
            "account_id",
            text("lower(name)"),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # The interval: every N days, weeks, months, or years.
    interval_value: Mapped[int] = mapped_column(Integer)
    interval_unit: Mapped[str] = mapped_column(String(10))
    # The first-Occurrence day (Europe/Rome calendar day). Every definition
    # always carries one: left empty at creation it is set to the creation
    # day (ADR-0024); it can be changed, never unset. An Occurrence's due
    # date is its own date — the due-date override is gone.
    start_date: Mapped[date] = mapped_column(Date)
    # A frozen (archived) definition: hidden from the main list, read-only,
    # no new Occurrences generated; unpaid/skipped Occurrences are cleaned
    # at freeze time (ADR-0028). freeze_date records when the freeze action
    # was taken, used for Budget exclusion rules.
    frozen: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    freeze_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class RecurringIncome(Base):
    """A definition of an income expected to repeat at a fixed interval
    (ADR-0011).

    The mirror of RecurringCost, deliberately not a generalization: the same
    field set and the same derived Occurrences, sharing the pure recurrence
    module (app.recurrence) unchanged. Freezing replaces the old hard
    delete: a frozen definition keeps its links, becomes read-only, and
    stops generating Occurrences (ADR-0028). Unfreezing restores it to
    active.
    """

    __tablename__ = "recurring_incomes"
    __table_args__ = (
        # Names are unique per Account, case-insensitively.
        Index(
            "uq_recurring_incomes_account_name_lower",
            "account_id",
            text("lower(name)"),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # The interval: every N days, weeks, months, or years.
    interval_value: Mapped[int] = mapped_column(Integer)
    interval_unit: Mapped[str] = mapped_column(String(10))
    # The first-Occurrence day (Europe/Rome calendar day). Every definition
    # always carries one: left empty at creation it is set to the creation
    # day (ADR-0024); it can be changed, never unset. An Occurrence's due
    # date is its own date — the due-date override is gone.
    start_date: Mapped[date] = mapped_column(Date)
    # A frozen (archived) definition: hidden from the main list, read-only,
    # no new Occurrences generated; unpaid/skipped Occurrences are cleaned
    # at freeze time (ADR-0028). freeze_date records when the freeze action
    # was taken, used for Budget exclusion rules.
    frozen: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    freeze_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DraftTransaction(Base):
    """A stored, unapproved record of a money movement produced by the
    Assistant (ADR-0036, issues #122/#123): the fields of a Transaction, any
    of which may still be missing, scoped to the Account like everything
    else. It is deliberately its own table, not a Transaction with a flag:
    every derived read (ADR-0001, ADR-0032, the Budget, the Duplicate check,
    Export, Backup) sums over `transactions` and never sees this one, so a
    Draft cannot leak into a Balance. The references are ON DELETE SET
    NULL: a Wallet deleted, a Category merged away or a Restore that
    replaced everything leaves the Draft in place with that field missing,
    and the create rules judge it at Approve time. The Recurring
    definitions it is meant to pay are rows of their own (`links`, issue
    #167), each going with its definition. The location fields are left
    out — the Assistant never sets them. Drafts never expire.
    """

    __tablename__ = "draft_transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[str | None] = mapped_column(String(20))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # The Europe/Rome calendar day the Assistant understood, or none: a
    # Draft is never ordered against the ledger, so the day is stored as a
    # day and becomes the Transaction's UTC timestamp only at Approve time.
    date: Mapped[OccurrenceDate | None] = mapped_column(Date)
    wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="SET NULL"), index=True
    )
    source_wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="SET NULL"), index=True
    )
    destination_wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="SET NULL"), index=True
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    description: Mapped[str | None] = mapped_column(Text)
    # Who produced the Draft (ADR-0039, issue #156): the Account's own
    # Assistant, or mirroring. A mirrored Draft has no Discard and keeps
    # its type, amount, date and Contact Wallet.
    origin: Mapped[str] = mapped_column(
        String(20),
        default=DraftOrigin.ASSISTANT.value,
        server_default=DraftOrigin.ASSISTANT.value,
    )
    # What Approving does to the ledger: add a Transaction (`new`), or
    # replace or remove one the Account already has (issue #158).
    purpose: Mapped[str] = mapped_column(
        String(20),
        default=DraftPurpose.NEW.value,
        server_default=DraftPurpose.NEW.value,
    )
    # Drafts that are Approved together share a key (ADR-0039); a mirrored
    # Draft carries the key of its pair (`app.services.bundle_keys`).
    bundle_key: Mapped[str | None] = mapped_column(String(64), index=True)
    # The Transaction a mirrored Draft mirrors, in the ledger of the
    # Account that recorded it. The Draft goes with it (ON DELETE CASCADE):
    # a proposal about a Transaction that is gone is nothing.
    mirror_transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), index=True
    )
    # The Contact link a mirrored Draft came over. The Draft goes with it
    # (ON DELETE CASCADE), in both directions and however the link ends —
    # cut, a Contact Wallet or an Account deleted, a Restore (ADR-0040): it
    # has no Discard, and nobody would be left to correct or withdraw it.
    contact_link_id: Mapped[int | None] = mapped_column(
        ForeignKey("contact_links.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # The Recurring definitions the Draft's Transaction is meant to pay
    # (ADR-0041, issue #167), in the order they were listed. Rows of their
    # own that go with the Draft; a list written anew replaces them.
    links: Mapped[list["DraftRecurringLink"]] = relationship(
        order_by="DraftRecurringLink.id",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )


class DraftRecurringLink(Base):
    """One Recurring definition a Draft Transaction is meant to pay
    (ADR-0041, issue #167): a Recurring Cost or a Recurring Income, exactly
    one of the two (the CHECK enforces it, as on RecurringLink). It is an
    intention, not a link: it pins no Occurrence — Approve turns each into
    a Recurring link under the Transaction's rules, paying what is oldest
    then — so the same definition may be listed more than once and nothing
    is unique. The list's order is the row id. A row goes with its Draft
    and with its definition (ON DELETE CASCADE): a definition deleted or a
    Restore leaves the Draft in place without that entry.
    """

    __tablename__ = "draft_recurring_links"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(recurring_cost_id, recurring_income_id) = 1",
            name="ck_draft_recurring_links_one_definition",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    draft_transaction_id: Mapped[int] = mapped_column(
        ForeignKey("draft_transactions.id", ondelete="CASCADE"), index=True
    )
    recurring_cost_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_costs.id", ondelete="CASCADE"), index=True
    )
    recurring_income_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_incomes.id", ondelete="CASCADE"), index=True
    )


class ContactInvitation(Base):
    """The pending invitation of one Contact Wallet (issue #155, ADR-0040):
    a token behind a link, and the name the inviter typed — all the opener
    is shown. A Wallet has at most one, and it is single-use by
    construction: opening it, revoking it, and freezing or linking its
    Wallet delete the row. It goes with its Wallet and its Account."""

    __tablename__ = "contact_invitations"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    wallet_id: Mapped[int] = mapped_column(
        ForeignKey("wallets.id", ondelete="CASCADE"), unique=True
    )
    inviter_name: Mapped[str] = mapped_column(String(80))
    token: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ContactLink(Base):
    """The tie between two Contact Wallets of two different Accounts, each
    standing for the other person (ADR-0040) — the one row two Accounts
    share. The inviter's side is the Wallet the invitation was created
    from; the invitee's is the Wallet the opener picked or created.
    `inviter_name` is the name the inviter typed, the only thing of one
    Account the other is shown.

    A Wallet is on at most one link (each wallet column is unique, and the
    service checks across the two), and two Accounts have at most one link
    between them (the unordered-pair index). Every foreign key cascades:
    deleting either Wallet or either Account — and a Restore, which
    replaces every Wallet — removes the link, so none can dangle."""

    __tablename__ = "contact_links"
    __table_args__ = (
        CheckConstraint(
            "inviter_account_id <> invitee_account_id",
            name="ck_contact_links_two_accounts",
        ),
        Index(
            "uq_contact_links_account_pair",
            text("least(inviter_account_id, invitee_account_id)"),
            text("greatest(inviter_account_id, invitee_account_id)"),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    inviter_account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    inviter_wallet_id: Mapped[int] = mapped_column(
        ForeignKey("wallets.id", ondelete="CASCADE"), unique=True
    )
    invitee_account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    invitee_wallet_id: Mapped[int] = mapped_column(
        ForeignKey("wallets.id", ondelete="CASCADE"), unique=True
    )
    inviter_name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DeletedMirror(Base):
    """What an Undo needs to believe a mirror key (issue #152): a mirrored
    Transaction an Account deleted, by id, the key it held and the Contact
    link its pair ran over. Undo restores the tie only when the client
    sends back that key for that Transaction and the Contact Wallet still
    carries that very link; a key the server never handed out, or one from
    under an earlier link, is ignored — mirroring starts when a link is
    made (issues #156, #160). The row goes with the link (ON DELETE
    CASCADE), so a later link between the same two people finds nothing,
    and with the Undo that uses it."""

    __tablename__ = "deleted_mirrors"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    # Not a foreign key: the Transaction is gone, and Undo brings it back
    # with this same id (ADR-0031).
    transaction_id: Mapped[int] = mapped_column(index=True)
    mirror_key: Mapped[str] = mapped_column(String(32))
    contact_link_id: Mapped[int] = mapped_column(
        ForeignKey("contact_links.id", ondelete="CASCADE"), index=True
    )
