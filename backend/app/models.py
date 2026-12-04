import enum
from datetime import date, datetime

# The Transaction class has a column named `date`; the Occurrence pin's
# annotation uses this alias so the class body doesn't shadow the import.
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
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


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
    own Assistant, or a Shared Expense written by a person's hand. Only an
    Assistant Draft can be Discarded."""

    ASSISTANT = "assistant"
    SHARED_EXPENSE = "shared_expense"
    # A Transaction another Account recorded by hand on its Contact Wallet
    # for this one (issue #146).
    MIRROR = "mirror"


class MirrorRole(str, enum.Enum):
    """Which half of a mirrored pair a Transaction is (ADR-0039): the one
    its Account recorded by hand, or the Approved mirror of it in the other
    Account's ledger — the twin, which is never mirrored back."""

    ORIGIN = "origin"
    TWIN = "twin"


class DraftPurpose(str, enum.Enum):
    """What Approving a Draft that came from another person does (ADR-0039):
    add its Transactions, replace the ones Approved before for the same
    origin, or only remove them."""

    NEW = "new"
    REPLACEMENT = "replacement"
    REMOVAL = "removal"


# The purposes that change what the Account already has — its Transactions
# for the same origin — rather than add to it: Approved only as a whole,
# never Approved alone, and dropped when a Restore replaces what they would
# change.
DRAFT_CHANGE_PURPOSES = (DraftPurpose.REPLACEMENT.value, DraftPurpose.REMOVAL.value)

# What the other side of a mirrored Transaction looks like to the Account
# that sees it: the one fact of another ledger it may see (ADR-0037).
# `change_pending`: a change this Account made to its half waits for the
# other Account's Approve (issue #147).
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
    """

    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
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
    # The optional Recurring Cost link (issue #57, ADR-0010): an Expense may
    # pin one Recurring Cost, paying exactly one Occurrence — the oldest
    # Unpaid one at link time. A Transfer whose destination is a Contact
    # Wallet may carry the same link (ADR-0027): money leaving the user's own
    # Wallet for a tracked person. `occurrence_date` is the paid Occurrence's
    # own date, stored and never recomputed: later edits to the Transaction's
    # date don't reassign it, and editing the cost's definition leaves
    # already-Paid Occurrences as they were. Unlinking or deleting the
    # Transaction nulls both columns (freeing the Occurrence); deleting the
    # Recurring Cost severs the link via ON DELETE SET NULL, the Transaction
    # surviving as an ordinary one. Income never carries a link.
    recurring_cost_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_costs.id", ondelete="SET NULL"), index=True
    )
    # The pin of the paid Occurrence (issue #57): the occurrence's own date,
    # stored at link time and never recomputed. Uses the OccurrenceDate
    # alias: the column named `date` shadows the import in this class body.
    occurrence_date: Mapped[OccurrenceDate | None] = mapped_column(Date)
    # The optional Recurring Income link (issue #61, ADR-0010/0011): the
    # mirror of the Recurring Cost link above — an Income may pin one
    # Recurring Income, paying exactly one Occurrence (the oldest Unpaid one
    # at link time) via the same shared `occurrence_date` pin. A Transfer
    # whose source is a Contact Wallet may carry the same link (ADR-0027):
    # money arriving from a tracked person. The same invariants hold: the
    # pin is stored, never recomputed; unlinking or deleting the Transaction
    # nulls both columns (freeing the Occurrence); deleting the Recurring
    # Income severs the link via ON DELETE SET NULL.
    # A Transaction is one type, so the two links never coexist: Expenses
    # carry only recurring_cost_id, Incomes only recurring_income_id, and a
    # Transfer only the one its pair's direction allows (ADR-0027).
    recurring_income_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_incomes.id", ondelete="SET NULL"), index=True
    )
    # The Shared Expense this Transaction came from (issue #141, ADR-0039),
    # or none: what lets a correction replace exactly the right rows, and
    # what keeps it from ever being mirrored. A Group that disappears leaves
    # an ordinary Transaction (ON DELETE SET NULL); a Restore rebuilds
    # Transactions without it.
    shared_expense_id: Mapped[int | None] = mapped_column(
        ForeignKey("shared_expenses.id", ondelete="SET NULL"), index=True
    )
    # The mirrored pair this Transaction belongs to (issue #146, ADR-0039),
    # or none. Both halves carry the same key, each in its own Account's
    # ledger: the one recorded by hand gets it when its mirror is proposed,
    # the twin when that Draft is Approved. A value, not a reference, so
    # one half going (a deletion, a Restore) leaves the other findable. A
    # Restore rebuilds Transactions without it.
    mirror_key: Mapped[str | None] = mapped_column(String(32), index=True)
    mirror_role: Mapped[str | None] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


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
    of the two definition FKs is set (the CHECK enforces it, mirroring the
    Transaction link columns); deleting a definition cascades its skips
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
    and the create rules judge it at Approve time. The location fields are
    left out — the Assistant never sets them. Drafts never expire.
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
    recurring_cost_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_costs.id", ondelete="SET NULL"), index=True
    )
    recurring_income_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_incomes.id", ondelete="SET NULL"), index=True
    )
    description: Mapped[str | None] = mapped_column(Text)
    # Where the Draft came from (ADR-0039, issue #141): the Account's own
    # Assistant, or a Shared Expense another person's hand wrote. A Draft
    # with a foreign origin has no Discard and keeps its amount, date and
    # Wallets. The mirror origin joins these with its own ticket.
    origin: Mapped[str] = mapped_column(
        String(20),
        default=DraftOrigin.ASSISTANT.value,
        server_default=DraftOrigin.ASSISTANT.value,
    )
    # The Shared Expense behind a Draft of that origin. The Draft goes with
    # it (ON DELETE CASCADE): a proposal about nothing is nothing.
    shared_expense_id: Mapped[int | None] = mapped_column(
        ForeignKey("shared_expenses.id", ondelete="CASCADE"), index=True
    )
    # The Drafts one Shared Expense means for this Account share a bundle
    # key and are Approved together, never in part (ADR-0039).
    bundle_key: Mapped[str | None] = mapped_column(String(64))
    # What Approving does to the ledger: add Transactions (`new`), replace
    # the ones Approved before, or only remove them. None for the Assistant.
    purpose: Mapped[str | None] = mapped_column(String(20))
    # The Transaction a Draft of the mirror origin mirrors, in the ledger of
    # the Account that recorded it (issue #146). The Draft goes with it (ON
    # DELETE CASCADE): deleted, replaced by a Restore or gone with its
    # Account, a proposal about nothing is nothing.
    mirror_transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), index=True
    )
    # The Account on the other side of a Draft of the mirror origin: the
    # one that recorded, edited or deleted the Transaction it follows
    # (issue #147). A removal follows a Transaction that is gone, so only
    # this says whose it was. The Draft goes with that Account (ON DELETE
    # CASCADE), and when the two stop sharing a Group: it has no Discard.
    mirror_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    # The Member whose Contact Wallet a line of a bundle touches (issue
    # #142): the Wallet of an Expense someone else paid, the destination of
    # a payer's Transfer. None is the payer's own Expense. It outlives the
    # Wallet reference, which a Restore or an unanswered "same person?"
    # leaves empty, so the Wallet can be filled in when the Account names it.
    contact_member_id: Mapped[int | None] = mapped_column(
        ForeignKey("group_members.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Group(Base):
    """A shared space where people record what they paid for each other
    (ADR-0037): the one table family owned by no Account. It carries no
    `account_id` on purpose — a Group is readable and writable by every
    Account that currently claims one of its Members, and by nobody else
    (app.services.groups.claimed_group_or_raise is that second
    authorisation rule, beside the per-Account scoping of ADR-0003)."""

    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    # The secret in the Group's one invitation link (issue #140): whoever
    # holds it may join. Revoking writes a new one, so the old link dies.
    invitation_token: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class GroupMember(Base):
    """A named person in a Group (CONTEXT.md "Member", issue #139). A
    Member is a name first: `account_id` is the Account that claimed it, or
    NULL for someone who never registered. Deleting an Account releases its
    claims (ON DELETE SET NULL) and the Member stays as a name (ADR-0037).

    `position` is the Group's Member order: assigned once, never reused or
    renumbered, so the leftover cents of an equal split always land on the
    same people. One Account claims at most one Member per Group, and names
    are unique within a Group case-insensitively — both are indexes, so a
    race cannot break them."""

    __tablename__ = "group_members"
    __table_args__ = (
        Index(
            "uq_group_members_group_name_lower",
            "group_id",
            text("lower(name)"),
            unique=True,
        ),
        Index("uq_group_members_group_position", "group_id", "position", unique=True),
        Index(
            "uq_group_members_group_account",
            "group_id",
            "account_id",
            unique=True,
            postgresql_where=text("account_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    position: Mapped[int] = mapped_column(Integer)
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class MemberLink(Base):
    """Which of an Account's Contact Wallets stands for a Member (ADR-0038):
    per-Account data about shared data. A Member with no link for an Account
    is "unresolved" for it — the Account has not yet said which Wallet that
    person is. One Contact Wallet may be linked to Members of several
    Groups, never to two Members of the same Group (a service rule: the
    Group is not a column here). The link goes with the Account, the Member
    or the Wallet (ON DELETE CASCADE): none of them is rewritten by it.

    A link with no Wallet is the other way to be unresolved (issue #150):
    the Account had a Contact Wallet for the Member and a Restore took it
    away. Unlike a Member with no link at all, it is never given a Wallet
    silently — the Account is asked which one it is."""

    __tablename__ = "member_links"
    __table_args__ = (
        Index(
            "uq_member_links_account_member", "account_id", "member_id", unique=True
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[int] = mapped_column(
        ForeignKey("group_members.id", ondelete="CASCADE"), index=True
    )
    wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SharedExpense(Base):
    """What a Member paid for the Group (CONTEXT.md "Shared Expense", issue
    #141): shared data like the Group itself, owned by no Account. It never
    writes into anyone's ledger by itself — each Account it concerns gets
    its own side through `app.services.shared_expenses` (ADR-0039).

    `date` is a Europe/Rome calendar day, like a Draft's. The paying Member
    and the Members of its Shares keep their rows for as long as this one
    exists (no ON DELETE on those references: the database refuses, the
    service says why). Who entered and who last changed it are remembered
    as Members, the only names a Group shows; a Member removed later leaves
    them empty (ON DELETE SET NULL).

    Deleting is soft (`deleted_at`): an Account that already Approved keeps
    Transactions pointing here until it Approves their removal, so the row
    must outlive the deletion. A deleted one holds nobody in the Group: a
    Member it named can be removed, and it then forgets who paid — the only
    way `payer_member_id` is ever empty (issue #143)."""

    __tablename__ = "shared_expenses"
    __table_args__ = (
        CheckConstraint(
            "payer_member_id IS NOT NULL OR deleted_at IS NOT NULL",
            name="ck_shared_expenses_live_has_payer",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[OccurrenceDate] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    description: Mapped[str] = mapped_column(Text)
    payer_member_id: Mapped[int | None] = mapped_column(
        ForeignKey("group_members.id"), index=True
    )
    entered_by_member_id: Mapped[int | None] = mapped_column(
        ForeignKey("group_members.id", ondelete="SET NULL"), index=True
    )
    changed_by_member_id: Mapped[int | None] = mapped_column(
        ForeignKey("group_members.id", ondelete="SET NULL"), index=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Share(Base):
    """The part of a Shared Expense that falls on one Member (CONTEXT.md
    "Share"). Exact to the cent, in the ledger's own money representation;
    a Shared Expense's Shares always sum to its amount, and a Member it was
    not for has no row."""

    __tablename__ = "shared_expense_shares"
    __table_args__ = (
        Index(
            "uq_shared_expense_shares_expense_member",
            "shared_expense_id",
            "member_id",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    shared_expense_id: Mapped[int] = mapped_column(
        ForeignKey("shared_expenses.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[int] = mapped_column(ForeignKey("group_members.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))


class DraftSharedExpense(Base):
    """A Shared Expense the Account's Assistant wrote, not yet in its Group
    (CONTEXT.md "Draft Shared Expense", issue #149, ADR-0036/0039): the
    fields of a Shared Expense, any of which may still be missing, plus the
    author's own side — the Wallet they paid with and the Category of their
    own Share. It is the author's own data, scoped to the Account like a
    Draft Transaction: no Group read ever selects from this table, so
    nothing here reaches another Account before Approve.

    The references are ON DELETE SET NULL, like a Draft Transaction's: a
    Group that is gone, a Member removed, a Wallet deleted or a Restore
    leaves the Draft in place with that field missing, and the Shared
    Expense rules judge it at Approve time."""

    __tablename__ = "draft_shared_expenses"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey("groups.id", ondelete="SET NULL"), index=True
    )
    date: Mapped[OccurrenceDate | None] = mapped_column(Date)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    description: Mapped[str | None] = mapped_column(Text)
    payer_member_id: Mapped[int | None] = mapped_column(
        ForeignKey("group_members.id", ondelete="SET NULL"), index=True
    )
    wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="SET NULL"), index=True
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DraftShare(Base):
    """A Member a Draft Shared Expense says it was for (issue #149). No row
    at all is the default: everyone in the Group, equally, whoever its
    Members are at Approve. Rows without an amount are an equal split among
    those Members only; rows with one are typed Shares. A Draft's rows are
    all of one kind."""

    __tablename__ = "draft_shared_expense_shares"
    __table_args__ = (
        Index(
            "uq_draft_shared_expense_shares_draft_member",
            "draft_shared_expense_id",
            "member_id",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    draft_shared_expense_id: Mapped[int] = mapped_column(
        ForeignKey("draft_shared_expenses.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[int] = mapped_column(
        ForeignKey("group_members.id", ondelete="CASCADE"), index=True
    )
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
