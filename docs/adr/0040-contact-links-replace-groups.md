# Contact links replace Groups

ADR-0037 and ADR-0038 added a Group: a space owned by no Account, with Members, stored Shared Expenses and a Group Tally. It was built in full (issue #138, branch `feat/groups-shared-expenses`, never merged) and then dropped: what was wanted from the start was only a quick way to enter an expense paid for several people, and to keep the two sides of a debt in step when the other person also has an Account. So there is no Group. Two things take its place:

- A **Shared Expense** is a choice in the Transaction form, not a stored record. Save writes ordinary Transactions — the user's Share as an Expense plus a Transfer to each ticked Contact Wallet, or one Expense on the Contact Wallet that paid — and nothing ties them together afterwards. No Transaction type is added.
- A **Contact link** ties one Contact Wallet of one Account to one Contact Wallet of another, each standing for the other person, made by an invitation link created from the Contact Wallet. While it holds, what either records on its Contact Wallet is **mirrored** to the other as a Draft Transaction.

Exactly this crosses from one Account to another, and nothing else: the name the inviter typed; the date and amount of a mirrored Transaction, plus its Description when it is a Share or something the contact paid; whether the other side is pending or Approved; a contentless "something changed" signal. An Account's email never crosses.

ADR-0039 stands — other Accounts only ever propose, a mirrored Draft has no Discard, an Approved one is corrected by a proposed replacement or removal — with mirroring as its only producer besides the Assistant.

**Status**: accepted. Supersedes ADR-0037 and ADR-0038. Amends ADR-0039 and ADR-0020.

## Considered Options

- **Keep Groups as built** — rejected: a stored Shared Expense that several Accounts edit needed correction bundles, a Group Tally that is not a balance, claims, leaving and rejoining, and Restore rules for all of them. None of it served the actual wish.
- **A fourth stored Transaction type** — rejected: every derived read (Balance, Budget, Reports, Export, Backup, the Android app) would have to learn that one row is part spending and part lending. An Expense plus Transfers is already right everywhere.
- **A visible "Share" label on the Transfers the form writes** — rejected as unneeded. The app still remembers which Transfers the form wrote, only so the other side is proposed an Expense and not money received.
- **Letting the receiver say "Expense or money received" on each Draft** — rejected: more work for the receiver and easy to get wrong.
- **Recording a Shared Expense someone else paid with everyone's Shares** — rejected: what two other people owe each other is in neither Contact Wallet the user holds, and it was the hardest Groups case (a Draft between two Accounts written by a third).
- **Keeping Contact links across a Restore** — rejected: a Restore replaces every Wallet, so each link would need a "which restored Wallet is it" rule. A Restore cuts them.
- **Detecting the same Shared Expense recorded by both people** — left out; the pending Draft above the ledger is the hint, and the duplicate is deleted by whoever entered it.

## Consequences

- A receiver sees only their own Share of a Shared Expense, never who else it was for.
- With three people of whom one paid, each of the other two records only their own debt; nobody sees the whole expense in one place.
- Because nothing ties the Transactions of one Shared Expense together, correcting its amount means correcting each Transaction; each correction is mirrored on its own.
- History from before a Contact link is never mirrored and Balances are never aligned, so the two sides may legitimately differ until someone records a correcting Transaction.
- Cutting a link, deleting the Contact Wallet or the Account, and a Restore all drop the pending mirrored Drafts between the two Accounts in both directions; Approved Transactions stay.
- Authorisation stays "scoped to the owning Account" for every table except the Contact link itself, which two Accounts share.
