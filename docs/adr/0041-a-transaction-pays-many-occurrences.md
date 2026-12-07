# A Transaction pays many Occurrences; a Recurring link carries no amount

One real payment often settles several dues: Chiara sends 200 € in one Transfer that covers the internet and the gas bill she owes, or one bank debit pays two Recurring Costs. The link was a single pair on the Transaction (ADR-0010/0011/0027: one definition, one pinned Occurrence), so the user had to record one Transaction per Occurrence — a ledger that no longer matches the bank statement — or leave the other Occurrences Unpaid forever.

A Transaction may now carry **several Recurring links**, each paying one Occurrence. This amends the "one link per Transaction" part of ADR-0010, ADR-0011 and ADR-0027; everything else in them stands.

- **Every linkable type.** Expense, Income, and the Contact-crossing Transfer of ADR-0027. One contract, not one per type.
- **One kind per Transaction.** The type — and for a Transfer the direction — still picks the kind (ADR-0027), so all of a Transaction's links are Recurring Cost links or all are Recurring Income links, never a mix.
- **Any Occurrences of that kind.** Different definitions, or several Occurrences of the same definition (two months of internet in one payment).
- **An Occurrence is still paid by at most one link.** "Paid" keeps its meaning; only the Transaction side became many.
- **A link carries no amount.** The Transaction's amount is never divided among its links nor checked against the definitions' amounts. The excess or shortfall stays where it already was: in the Contact Wallet's Balance, or unseen by the Budget.
- **Discretionary stays all-or-nothing.** An Expense with at least one link drains nothing from Spendable Today, whatever its amount. A mixed purchase is still two Expenses.
- **Each link pays the oldest Unpaid, un-Skipped Occurrence at link time**, pinned and never reassigned. The user never picks the date. Links added in one write resolve in the order given, so the same definition twice pays its next two Occurrences.
- **Editing keeps existing pins.** Untouched links keep their Occurrence; only added links resolve; a removed link frees its Occurrence alone. Deleting the Transaction frees all of them. The links a write drops are freed before its new links resolve, so removing a link and adding the same definition back in one edit lands on the same Occurrence. Removing a link can leave a hole — October Unpaid before a Paid November — and the next link to that definition fills the hole, because it is the oldest Unpaid.
- **A write is atomic.** If any link cannot be made — frozen or missing definition, wrong kind — the whole write is rejected with a rule error; nothing is saved in part and nothing is ever severed silently (ADR-0027's edit rule, extended). A frozen definition cannot take a new link; existing links to it stay (ADR-0028).
- **One shape.** The list of links replaces the single-link fields in storage and in the API; existing links are migrated into it and the old fields removed. Web and Android ship together.
- **Every surface follows.** A Draft Transaction carries a list of intended definitions, pinned at Approve time as before; the Assistant may propose several; a mirrored Draft leaves the links to the receiver and a replacement carries all of the receiver's current links forward. The Backup gains a Links sheet, one row per link, and Restore still reads Backups with the old three columns (ADR-0030). The ledger Export and the Import stay link-free (ADR-0015).
- **Display.** A ledger row names all its linked definitions; the Recurring screen's linked-Transactions view lists the Transaction under each definition it pays, at its full amount.
- **The form.** Repeatable link rows, each showing the Occurrence it will pay. Kind can only change on a new Transaction (type and Transfer Wallets are fixed on edit): the rows are then cleared with an inline notice saying how many were removed.

## As built

Where the build is more precise than the decision above, or than the spec (#163):

- **A write's `links`.** On a create, `links` left out is no links. On an edit, `links` left out leaves the stored links and their pins untouched — a date or amount edit never sends them — and an empty list (or null) removes them all.
- **Order.** A Transaction's links read back in the order they were made: the links an edit keeps come first, in the order they had, then the ones it added, in list order. An edit cannot reorder kept links.
- **A Draft's entries state their kind.** A Draft Transaction lists `{kind, definition_id}`, not bare definition ids: it may have no type yet to tell the kind, and the two kinds number their definitions apart.
- **Undo is the undo of a delete.** The product has no undo of an edit (CONTEXT.md, Undo), so the spec's "undo of an edit restores the links" has nothing to extend; adding one is its own decision.
- **Restore applies the kind rule.** A Backup whose link is of a kind its Transaction cannot carry — a Recurring Cost on an Income, two kinds on one Transaction, any link on a Transfer between two own Wallets or on an Opening Balance — is refused whole, like one that pays an Occurrence twice. Restore, the ledger's writes and the Assistant's Drafts read the rule from one place.
- **A refusal says which link.** The rule error of a link that cannot be made names its definition, and the Occurrence where one is at stake, in the user's Language. A definition that is another Account's or missing is still answered 403 (ADR-0003), and that 403 names its rule so the form says it at the links like the others.
- **A link without an Occurrence can still come back.** Links stored before an Occurrence date was required (an old Undo, an old Backup with a blank date) pay nothing yet keep an Expense from being Discretionary. Undo and Restore still accept them as they were: refusing them would stop a Backup or an Undo that holds one from working at all.
- **A pending replacement follows the links.** A replacement or removal Draft waiting in an Account lists what its Transaction pays now: it is relisted when that Account edits the Transaction's links, and when the other side corrects again.

## Considered Options

- **Split the amount among the links** — rejected: no figure reads a link's amount (Paid, Backlog and Monthly Spendable count Occurrences by due date), so the split would be data the user must enter and keep summing to the total for nothing.
- **Drain the excess of a linked Expense** (amount minus the linked definitions' amounts) — rejected: the Budget is derived, so every past month with a linked Expense whose amount differs from its definition's would change, a 32 € bill against a 30 € definition would drain 2 € each time, and the definition's amount would start to matter to links.
- **Partial payments** (several Transactions paying one Occurrence) — rejected as out of scope: it needs the amounts this decision keeps out.
- **Multiple links on Contact-crossing Transfers only** — rejected: two link shapes across the form, Drafts, the Assistant and the Backup for a need that Expenses and Incomes share.
- **Keep the single-link fields beside the list** — rejected: two sources of truth for "Paid".
- **A multi-select of definitions** — rejected: it cannot name the same definition twice.
- **Several values in the Backup's existing cells** — rejected: definition names are free text, so any delimiter can collide with one.

## Consequences

- An older installed Android build can no longer set or read links against the updated server.
- A Transaction appears under several definitions at its full amount, so per-definition sums of linked Transactions can exceed what was really paid.
- A reader should not "fix" the missing split or the all-or-nothing Discretionary rule without reopening this decision.
