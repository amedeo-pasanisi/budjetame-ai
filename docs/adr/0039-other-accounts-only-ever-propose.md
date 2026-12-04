# Other Accounts only ever propose

With Groups (ADR-0037), something another person does can concern my ledger: Marco enters a dinner that names me, or records a Transfer on the Contact Wallet he holds for me. The app never creates Transactions on its own, and a Balance or Budget moved by someone else's typo would break the trust the ledger rests on. So nothing another Account does ever creates, changes or deletes a Transaction of mine. It arrives as **Draft Transactions**, which count for nothing until I Approve them (ADR-0036, whose Draft Transaction now has a second producer besides the Assistant).

- A Shared Expense gives each Account it concerns one bundle of Draft Transactions — the payer's: an Expense for their own Share plus a Transfer to each other Member's Contact Wallet; a non-payer's: one Expense on the payer's Contact Wallet — Approved whole, with the paying Wallet and Category chosen once.
- A Draft that came from another Account has **no Discard**: it is Approved or it stays pending. Whoever disagrees talks to the person who entered it, and that person corrects or deletes what they entered — a pending Draft then changes or vanishes by itself. Discard remains only for what one's own Assistant wrote.
- A Transaction that came from a Shared Expense is never mirrored: the other Account already has its own bundle for it.
- Editing a Shared Expense updates Drafts not yet Approved; for an Approved one it proposes a new Draft that replaces the original Transaction when Approved. Deleting it only proposes the removal. Mirrored Transactions follow the same rule in both directions, and an Approved mirror is never mirrored back.
- The exception is one's own hand: an Account entering a Shared Expense it paid itself picks the Wallet and Category in that form, and its own Transactions are created on Save.
- The Assistant stays inside the same wall from the other side: a dictated split is a Draft Shared Expense only its author sees, entering the Group at Approve.

**Status**: accepted. Extends ADR-0036. Amended by ADR-0040: there is no Group or stored Shared Expense; mirroring over a Contact link is the only way another Account proposes.

## Considered Options

- **Write the Transactions directly into every member's ledger** — what Splitwise's balances effectively do, and the least friction; rejected: another person could move my Balance, Net Worth and Spendable Today, and the "app never creates Transactions" non-goal would fall.
- **Nothing reaches the ledger; the Group is a separate world** — rejected: the debt would live in two unconnected places, and the Contact Wallet Balance (ADR-0038) would mean nothing.
- **Edits propagate into Approved Transactions** — rejected for the same reason as direct writes.
- **Letting the receiver Discard another Account's Draft** — the first design, tried in a prototype; rejected: a Discard let two ledgers disagree for good with nobody obliged to resolve it, and a discarded removal kept Transactions for a Shared Expense that no longer existed.
- **Applying a deletion to everyone's ledger at once** — it would end the disagreement immediately; rejected because it is another person changing a Balance.
- **Approving the Drafts of a bundle one by one** — rejected: a half-approved bundle leaves a Balance wrong in a way that is hard to spot.

## Consequences

- A Group and a ledger can disagree only by something being left pending, never by a refusal; the signal is each side's pending / Approved state, which the other Members can see. A dispute is settled between people, outside the app, and ends with the author's correction or deletion.
- A proposed removal that is never Approved leaves Transactions for a Shared Expense that no longer exists; the Draft stays pinned as the reminder.
- A Transaction must remember the Shared Expense or mirror it came from, so a correction can replace it. A Restore loses that tie (ADR-0030 rebuilds by name), after which a correction arrives as a fresh Draft rather than a replacement.
- Drafts never expire and an active Group produces many; an Account that claims a Member late receives the whole history at once.
