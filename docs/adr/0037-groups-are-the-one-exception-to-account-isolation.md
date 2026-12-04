# Groups are the one exception to Account isolation

Every row in the app belonged to exactly one Account and was invisible to all others (ADR-0020, inheriting ADR-0003's scoping). Splitting expenses with other people the way Tricount and Splitwise do cannot be done inside that rule: two people have to see the same record. We add a **Group** — its Members and its Shared Expenses — as a space owned by no Account and visible to every Account that has claimed one of its Members. Isolation is otherwise untouched: Wallets, Transactions, Categories, Recurring definitions and the Budget stay private.

Exactly this crosses from one Account to another, and nothing else:

- a Group's contents: Member names, whether each is claimed, Shared Expenses with their Shares, the Group Tally derived from them;
- the date and amount of a Transaction recorded on a Contact Wallet that stands for a Member another Account claimed (the mirror) — never its Description, Category or Geographic Location;
- one word about the other side's ledger: whether their side of a Shared Expense or a mirror is pending or Approved;
- a contentless "something changed" signal to an open app.

An Account's email is never shown to another. A Member is a name first and may never be claimed, so one can split with people who never register. Joining is by one revocable invitation link per Group.

**Status**: superseded by ADR-0040 (Contact links replace Groups).

## Considered Options

- **Personal split only** (a faster way to enter one's own share and the Transfers to Contact Wallets, nothing shared) — it fits the existing model with no exception at all and was the recommended option; rejected because the point was that the other people see and enter the same expenses.
- **Members must be registered Accounts** — rejected: the feature would be useless until every friend signs up.
- **Per-Member email invitations** — rejected: they need verified email delivery, a stated non-goal; one link where the joiner picks their name does not.
- **Any member can delete the Group** — rejected: one tap would erase it for everyone. A Group ends when no Account claims any Member, and a Member with a Share or a payment is never removed.

## Consequences

- "Scoped to the owning Account, foreign data gets a 403" no longer describes every table: Group data is authorised by claim, and that second rule must be as airtight as the first.
- A Backup carries no Group, and a Restore must not rewrite one: it keeps the Account's claims and re-attaches Members to the restored Contact Wallets by name (ADR-0030).
- Deleting an Account releases its claims; its Members stay as names.
- There are no notifications of any kind: an open app is told that something changed and re-reads its own data; a closed app learns nothing until opened.
