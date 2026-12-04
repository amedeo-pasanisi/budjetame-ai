# A Member is a Contact Wallet, and a Group has no balance

Tricount and Splitwise keep a balance per group: expenses raise it, recorded settlements lower it, and the group is "settled" at zero. We do not. For each Account in a Group, every other Member **is** one of that Account's Contact Wallets — picked or created on joining, an ordinary Wallet that outlives the Group — and what two people owe each other is that Wallet's Balance, across every Group and everything outside them. A repayment is an ordinary Transfer in the payer's own ledger, entered in no Group; there is no Settlement record and no new kind of money movement. Debts are strictly between the Member who paid and the Member it was for, never rerouted through a third.

A Group therefore cannot know what is outstanding. Its page shows the **Group Tally** — per pair of Members, the net of their Shares in that Group — labelled as what the Group generated, with the Contact Wallet Balance beside it as the real figure.

To keep the two sides of a debt from drifting apart, every Transaction an Account records on a claimed Member's Contact Wallet is proposed to the other Account as a mirrored Draft Transaction (date and amount only), from the day the two first share a Group and for as long as they share one.

**Status**: superseded by ADR-0040 (Contact links replace Groups).

## Considered Options

- **A Settlement record in the Group** (Member pays Member, reaching both ledgers as Draft Transfers) — it would give a true per-Group outstanding figure; rejected because paying a contact is already a Transfer and a second way of saying the same thing was not wanted.
- **Tagging a Transfer with the Group it repays** — rejected: it is the Settlement again, and a repayment often covers several Groups and a coffee outside all of them.
- **A separate Member-to-Contact-Wallet mapping, chosen lazily** — rejected: there must be no difference between a Contact Wallet and a Member, so the Wallet exists from the moment of joining.
- **Simplified debts** ("Chiara pays Marco instead of you") — rejected: the result matches no Contact Wallet Balance anyone holds.
- **Matching Members to existing Contact Wallets by name** — rejected: silent reuse merges two different Marcos into one debt, silent renaming splits one Marco in two. The Account is asked "same person?".

## Consequences

- The Group Tally never returns to zero when debts are paid; it must never be called a balance.
- No one sees where two other Members stand with each other beyond their Group Tally.
- Joining a ten-person Group creates nine Contact Wallets; they follow the ordinary freeze and delete rules and nothing removes them when the Group ends.
- A Contact Wallet's Balance mixes Group and non-Group dealings by design; history from before two Accounts connected is never mirrored, so the two sides may legitimately start from different Balances.
