# Budjetame

A personal finance app where each person has their own Account. Money lives in Wallets; every balance is derived from the Wallet's transaction history, and Net Worth is the sum of all Wallet balances.

## Language

**Account**:
A person's login identity and personal data space. Created by email+password registration or by a first Google sign-in (auto-provisioned). All data is scoped to the Account that owns it — no Account can see or touch another's. Its email is proven once its owner has signed in with Google or set a password from a reset email; registration alone proves nothing, and an unproven Account loses its password at its first Google sign-in.
_Avoid_: user, profile

**Wallet**:
Any money-holder in the system. Four types: Checking, Credit Card, Cash, Contact.
_Avoid_: account, bank account

**Contact Wallet**:
A Wallet that represents a person or organization whose debts with the user are tracked (e.g. "Marco"). A positive balance means they owe you; a negative one means you owe them. Money moves in and out via Transfers, and an Expense on it records consumption the contact paid for. It may carry a Contact link to the Contact Wallet that person's own Account holds for the user.
_Avoid_: third-party account, friends account, IOU

**Transaction**:
A dated money movement recorded on one or two Wallets. Types: Expense, Income, Transfer, Opening Balance.
_Avoid_: entry, movement, operation, record

**Expense**:
A Transaction that decreases a Wallet's balance — money leaves the user's control, or, on a Contact Wallet, the contact paid for the user's consumption.
_Avoid_: spending, outgoing, payment

**Income**:
A Transaction that increases a Wallet's balance — money comes into the user's control.
_Avoid_: earning, incoming, deposit

**Transfer**:
A Transaction that moves money from a Source Wallet to a Destination Wallet. Net Worth never changes, it never carries a Category, and the source and destination must be different Wallets — when the pair is exactly one own (non-Contact) Wallet and one Contact Wallet, it may also carry Recurring links of the matching direction: from a Contact Wallet they pay Recurring Income Occurrences, to a Contact Wallet they pay Recurring Cost Occurrences (ADR-0027).
_Avoid_: internal transfer, move

**Recurring link**:
The tie between one Transaction and one Occurrence it pays. A Transaction may carry several, all of one kind — an Expense or a Transfer to a Contact Wallet pays Recurring Cost Occurrences, an Income or a Transfer from a Contact Wallet pays Recurring Income Occurrences — and they may pay Occurrences of different definitions or several Occurrences of the same one. An Occurrence is paid by at most one Recurring link. A link carries no amount: the Transaction's amount is never divided among the Occurrences it pays, nor checked against theirs.
_Avoid_: recurring reference, payment allocation, split

**Recurring definition**:
A Recurring Cost or a Recurring Income, when the kind does not matter: the name, amount, interval and start date one of them carries, with the same lifecycle — created, edited, frozen, unfrozen — and the same derived Occurrences on both sides. The two kinds stay two resources and two screen sides (ADR-0011); the code behind them is one implementation that takes the kind as a value (ADR-0033).
_Avoid_: recurring item, recurring entry, recurring template

**Recurring Cost**:
A definition of a cost expected to repeat at a fixed interval (every N days, weeks, months, or years), with a name and a fixed amount. It produces derived Occurrences; each payment is still recorded by hand as a linked Expense — or, when the payee is tracked as a Contact Wallet, as a linked Transfer to that Wallet (ADR-0027) — whose Wallet and Category are chosen at Transaction creation time; the definition itself never carries them. The app never creates Transactions on its own. Freezing a Recurring Cost keeps its links intact (Definition: Frozen Recurring Cost).
_Avoid_: monthly cost, fixed cost, subscription, recurring transaction

**Recurring Income**:
A definition of an income expected to repeat at a fixed interval (every N days, weeks, months, or years), with a name and a fixed amount. It produces derived Occurrences; each receipt is still recorded by hand as a linked Income — or, when the payer is tracked as a Contact Wallet, as a linked Transfer from that Wallet (ADR-0027) — whose Wallet and Category are chosen at Transaction creation time; the definition itself never carries them. The app never creates Transactions on its own. Freezing a Recurring Income keeps its links intact (Definition: Frozen Recurring Income).
_Avoid_: recurring earning, paycheck, salary entry

**Frozen Recurring Cost**:
A Recurring Cost that was frozen rather than deleted. It stays in the database with its linked Transactions viewable; while frozen it is read-only — no field can be edited, no new Occurrences are generated — and it appears only in the Recurring Costs screen's collapsed Frozen Recurring section. Unfreezing restores it to active: full editability, Occurrence generation resumes on the natural cycle from the original start date (the first due date on or after the unfreeze date). A Frozen Recurring Cost with no linked Transaction can be Deleted (Definition: Delete).
_Avoid_: deleted recurring, archived cost

**Frozen Recurring Income**:
A Recurring Income that was frozen rather than deleted. Mirror of Frozen Recurring Cost: read-only, collapsed section, unfreeze restores Occurrence generation, and one with no linked Transaction can be Deleted.
_Avoid_: deleted recurring, archived income

**Occurrence**:
One derived due instance of a Recurring Cost or Recurring Income, computed from the definition's start date plus k×interval (k = 0 is the start date itself). Its due date is its own date. Every definition has a start date: one left empty at creation is set to the creation day, so a fresh definition's first Occurrence is its creation day; afterwards the date can only be changed, never unset (ADR-0024). Each Occurrence is either Paid — exactly one linked Transaction covers it: an Expense or a Transfer to a Contact Wallet for a Cost (ADR-0027), an Income or a Transfer from a Contact Wallet for a Recurring Income (ADR-0027) — Unpaid, or Skipped: the user marked it as not applying, so it never enters the Backlog, never counts toward Monthly Spendable, and a link can never cover it. Un-skipping restores it to Unpaid.
_Avoid_: instance, cycle, due event

**Occurrence Timeline**:
One Recurring Cost's or Recurring Income's Occurrences as a single derived value: the definition (start date, interval), the pins of the Occurrences its linked Transactions pay, the skips the user excused, and its freeze date when frozen, loaded once and answering every question the app asks of them — which Occurrences are due in a month, the Backlog, the next due date, the Occurrence a new link pays, the Occurrences section's rows. A frozen definition's Timeline ends the day before its freeze date (ADR-0028): nothing is due, payable, or skippable from that day on, while the Occurrences before it still count in their months.
_Avoid_: occurrence list, schedule, calendar

**Backlog**:
A Recurring Cost's or Recurring Income's Unpaid, un-Skipped Occurrences whose due date is today or earlier — the red "N unpaid" badge on the Recurring screen. A definition with a non-empty Backlog shows that badge.
_Avoid_: arrears, overdue list, overdue

**Due Month**:
The month of a Recurring Cost's or Recurring Income's oldest Unpaid, un-Skipped Occurrence — past, current or future. The Recurring screen groups its active definitions into one section per Due Month, oldest first; each definition appears once, and paying or skipping that Occurrence moves it to the month of the next one. A frozen definition has no Due Month.
_Avoid_: payment month, overdue section, next due month

**Budget**:
The per-month spending frame that answers "how much can I spend today": each day the Daily Allowance accrues into Spendable Today and Discretionary Expenses drain it. Each month is its own frame — the Budget resets on the 1st. It is purely derived from Recurring definitions and Transactions, never stored, and recomputes retroactively when they change.
_Avoid_: allowance, daily budget, pocket money

**Monthly Spendable**:
A month's Budget total: the sum of the Recurring Income Occurrences due in that month minus the sum of the Recurring Cost Occurrences due in it, counted by due date whether paid or not — Skipped ones never count. When negative, the Daily Allowance floors at 0.
_Avoid_: monthly available, free money, disposable income

**Daily Allowance**:
The Monthly Spendable divided by the number of days in the month, floored to the cent, with the leftover remainder landing on the last day of the month. One unit accrues into Spendable Today per calendar day.
_Avoid_: daily amount, per-day budget, daily rate

**Spendable Today**:
The Budget bucket right now: the Daily Allowances accrued from the 1st through today minus the Discretionary Expenses dated in that span. It may go negative — future accruals repay the debt — and while negative it is shown as 0. Resets to 0 on the 1st of each month.
_Avoid_: available today, remaining budget, balance left

**Remaining Monthly Spendable**:
The part of the Monthly Spendable still spendable in the current month: the Monthly Spendable minus the Discretionary Expenses dated from the 1st through today. It includes today's unspent bucket and every future day's accrual, and it may go negative when the month's spending already exceeds the whole frame; a future-dated Discretionary Expense reduces it only once its date arrives.
_Avoid_: remaining budget, money left, unspent

**Monthly Savings**:
What a month's Budget left over: the Monthly Spendable minus all of that month's Discretionary Expenses — the Remaining Monthly Spendable as it stood on the month's last day. It is one signed figure: positive when the month stayed under its Budget, negative when it exceeded it. For the month still running it is the Remaining Monthly Spendable so far, and for a month not yet started it is that month's Monthly Spendable minus any Discretionary Expense already dated in it. It is a Budget figure, not a measure of what the Wallets gained: a one-off Income never raises it, and a Recurring Cost Occurrence due in the month counts whether paid or not. Like the Budget it is never stored, so a past month's figure changes when a Recurring definition, a skip, a link or a Transaction of that month changes.
_Avoid_: savings (alone), net, cash flow, profit, loss (as a separate thing), savings rate

**Discretionary Expense**:
An Expense that does not pay a Recurring Cost Occurrence — i.e. it carries no Recurring link. An Expense with at least one Recurring link is not Discretionary for its whole amount, whatever that amount is. The only thing that drains Spendable Today.
_Avoid_: free spending, unlinked expense, fun spending

**Category**:
A user-defined label that groups Transactions of one type. Each Category is either expense-only or income-only and can only be attached to Transactions of that type. Names are unique case-insensitively within their type: an expense "Food" and an income "Food" can coexist.
_Avoid_: tag, label, group

**Uncategorized**:
An Expense or an Income that has no Category, whether none was chosen or its Category was deleted. A Transfer or an Opening Balance is never Uncategorized: it can never carry a Category, so it is not missing one. In Italian the term is "Senza categoria", on the dashboard pie and in the ledger alike.
_Avoid_: no category, none, unassigned, other; in Italian: nessuna, non categorizzato

**Description**:
A free-text note a user attaches to a Transaction, optional and up to 500 characters. A blank or missing description is treated as the same value (e.g. by import duplicates).
_Avoid_: note, memo, reference

**Duplicate**:
An import row that matches an existing Transaction, or an earlier row of the same file, on date, amount, type, wallet(s), category, and description (Transfers key on date, amount, source and destination Wallets, and description). Duplicates are skipped by the import unless the row is verified into a different key.
_Avoid_: repeated row, double entry

**Merging**:
The outcome of renaming a Category to the name of an existing Category of the same Type: the existing Category survives with its name, icon, and color; the renamed Category's Transactions move to it; the renamed Category is deleted. A rename that collides merges instead of failing.
_Avoid_: combining, renaming-into

**Balance**:
The current amount of a Wallet, always computed as the sum of its Transactions, never stored.
_Avoid_: stored balance, ledger balance

**Net Worth**:
The algebraic sum of the balances of all Wallets, including Contact Wallets and frozen ones (always €0). Transfers never change it.
_Avoid_: total assets, equity

**Frozen Wallet**:
A Wallet deleted at balance exactly €0. It stays in the database with its Transactions viewable; while frozen it is read-only — no Transactions can be created, edited, or deleted on it — and it appears only in the Wallets screen's collapsed Frozen Wallets list. Unfreezing restores it to active: it returns to its type section, accepts Transactions again, and its existing Transactions become editable again. A Frozen Wallet no Transaction has ever touched can be Deleted (Definition: Delete).
_Avoid_: deleted wallet, trashed wallet, archived wallet

**Delete**:
The permanent removal of a Frozen Wallet or a frozen Recurring definition that has no history: a Wallet no Transaction has ever touched — not as its Wallet, not as a Transfer leg, not by an Opening Balance — or a Recurring Cost or Recurring Income no Transaction is linked to. Only a frozen thing can be deleted, and only a history-free one: nothing is severed and no Balance or Budget changes, because there was nothing to change. Anything with history is never deleted; it stays frozen, and Freeze remains the one action on an active row. A delete is a single tap followed by an Undo window, like deleting a Transaction: Undo brings back the same Wallet or definition, still frozen, in the Frozen section.
_Avoid_: remove, purge, erase, archive; and never "delete" for freeze — a Frozen Wallet is not a deleted one

**Opening Balance**:
A Transaction created when a Wallet is started with a nonzero initial balance (must be ≥ €0). It counts toward the Wallet's balance but never toward income/expense statistics.
_Avoid_: initial transaction, seed entry

**Geographic Location**:
An optional set of coordinates (latitude/longitude) attached to a Transaction, optionally carrying a Place reference. The maps link is built on the frontend from the Place when present, else from the coordinates; the link itself is never stored as text.
_Avoid_: maps link, location text

**Place**:
A named spot on the map (e.g. "Esselunga") that a Geographic Location may carry alongside its coordinates, together with an optional provider-specific reference ID (e.g. a Google place_id). Only a name-search pick or a tap on the Google map produces a Place; Leaflet taps, GPS, and imports attach coordinates alone. Google's map UI calls them points of interest (POIs); the provider API and the stored reference ID use the word place (place_id).
_Avoid_: address, venue, POI

**Import Draft**:
The unconfirmed state of an import: the parsed rows, verification edits, and row selections, kept while the user leaves the Import screen. It is discarded only by Cancel, picking another file, or a successful import.
_Avoid_: pending import

**Preview**:
The review step of an import before any Transaction is written: every row is classified ready, duplicate, or problem, and can be verified. Wallets and Categories created from the row editor during the Preview are real immediately — only Transactions wait for the import's confirmation.
_Avoid_: verification phase

**Revalidation**:
Re-running a Preview row through the import's resolution and rules: as one edited row is saved, as every problem row is re-checked when the Preview resumes, and as the problem rows referencing a Wallet or Category created from the row editor are re-validated in one batch. A row that re-validates flips to Ready, Duplicate, or a Problem with its message narrowed to what remains.
_Avoid_: re-check, refresh, re-scan

**Verification**:
The act of editing a Preview row — date, amount, type, wallet(s), category, description, location — so it becomes acceptable for import. A verified row is re-validated against the database as it is saved.
_Avoid_: fixing rows

**Export**:
A generated .xlsx of the Account's Transactions in the import template's format, downloaded from the ledger with the current filters and search applied. It carries only what the template carries: Opening Balance Transactions are left out (the template's type vocabulary has no value for them), Recurring links are never carried, and Places flatten to coordinates. Re-importing an Export into the same Account flags every row as a Duplicate; into a fresh Account it restores the ledger once its Wallets and Categories exist. Not to be confused with a Backup, which is complete.
_Avoid_: dump, statement

**Ledger jump**:
What a Wallet, Category, or Recurring definition row's whole-surface tap does: it opens the Transactions tab with the ledger already filtered to exactly that Wallet, that Category, or — for a Recurring Cost or Recurring Income — that definition's linked Transactions — the previous filters, search, and open Filters panel are all reset by the jump, and a Frozen Wallet's history lands read-only. Editing the row is the card's separate trailing Edit button, never the tap itself. A Category row under the dashboard's category pie, on the Expenses or the Incomes side, jumps too, and that jump also carries the month the pie is showing, as the ledger's date range from the month's first day to its last, so the ledger lists the Transactions behind the row's figure. The pie's Uncategorized row jumps as well, to that month's Uncategorized Expenses or Uncategorized Incomes, whichever side was showing. The month is copied once: afterwards the pie's month and the ledger's dates change independently. A jump from the Categories screen carries no dates.
_Avoid_: transactions filtering on card tap, row-tap filter, filter shortcut

### Shared Expenses

**Shared Expense**:
An Expense entered with "Split with others" on, for something paid for several people: a date, an amount, a Description, who paid, and — when the user paid — the Contact Wallets it was also for, each with a Share. It is a way of entering, not a thing that is stored: Save writes ordinary Transactions — the user's own Share as an Expense plus one Transfer to each Contact Wallet it was for, for theirs, or, when a Contact Wallet paid, one Expense on that Contact Wallet for the user's Share — and afterwards nothing ties them together; each is corrected or deleted like any other Transaction. In Italian the term is "Spesa condivisa".
_Avoid_: expense (alone), group expense, split, bill, shared transaction

**Share**:
The euro amount of a Shared Expense that one person consumed. The Shares of a Shared Expense always sum exactly to its amount; they are either equal or typed one by one. What someone owes for a Share, they owe to whoever paid. In Italian the term is "Quota".
_Avoid_: quota (in English), portion, split, part

**Contact link**:
The tie between two Contact Wallets of two different Accounts, each standing for the other person. It is made through an invitation link created from a Contact Wallet, on which the inviter types the name they go by; the Account that opens it picks or creates the Contact Wallet that stands for the inviter. A Contact Wallet carries at most one. While it holds, what either Account records on its Contact Wallet is mirrored to the other. Either side can cut it, and each keeps its Wallets and Transactions.
_Avoid_: group, member, friend, connection, sync

**Mirroring**:
What a Contact link does: a Transaction one Account records on its linked Contact Wallet is proposed to the other Account as a Draft Transaction on the Contact Wallet it holds in return, so the two Balances stay in step. Nothing enters the other ledger before that Account's Approve.
_Avoid_: sync, sharing, copy

### Assistant

**Assistant**:
The conversational agent, reachable from every tab, that turns what the user says or types — in the Account's Locale — into Draft Transactions; something paid for several people becomes the Draft Transactions a Shared Expense would write. It writes a Draft Transaction at once with what it understood, answers in writing with a one-line summary of each, asks at most one question and only when a spoken name matches more than one existing Wallet, Category or Recurring definition, and corrects or discards the Draft Transactions of the open conversation on request ("no, it was 5 euro", "scrap that"). It never creates a Transaction, a Wallet or a Category, and it never speaks aloud.
_Avoid_: vocal assistant, voice assistant, chatbot, bot, agent

**Dictation**:
One spoken sentence to the Assistant, heard in the Account's Locale. A Dictation starts on its own when the Assistant opens, and again each time the user taps the microphone while no reply is pending. A short tone marks the moment it is really listening and another its end; a Dictation the user refuses the microphone to never starts, makes no sound and is no failure. Only a Dictation that fails for a reason the user did not choose says so. It ends when the user falls silent or taps the microphone again, and what was heard is sent as the next turn straight away, after anything already typed in the box. Using the box while it listens — typing, or sending what is typed — cancels it. Closing the Assistant drops it without sending. A Dictation that heard nothing sends nothing.
_Avoid_: registration, recording, voice note, voice message

**Quick Dictation**:
The Assistant opened on its own from outside the app — the Quick Settings tile, the app-icon shortcut, or the name "Record Budjetame" spoken to the phone — as a card over whatever is on screen, without the app's tabs. It starts a Dictation at once, shows the reply, stays open and listens again for the Assistant's one question, and closes by itself once the reply needs nothing more; "open in app" leads to the Draft Transaction in the ledger. It is voice only: there is no box to type in, and a misheard Draft is corrected by saying so or in the app. It needs the phone unlocked, and when it cannot run — signed out, no Assistant Settings, offline — it says so in one line with a way into the app, and never keeps the Dictation for later. Android only.
_Avoid_: overlay, widget, voice shortcut, "Ok Google" action

**Draft Transaction**:
A stored, unapproved record of a money movement produced by the Assistant or by mirroring: the same fields a Transaction carries, any of which may still be missing, scoped to the Account like everything else. It is not a Transaction: it counts toward no Balance, Net Worth or Budget, appears in no dashboard figure, Export, Backup or Restore, and takes no part in the Duplicate check. It sits pinned above the ledger on the Transactions tab until it is Approved or Discarded — or, when it came from another Account, until it is Approved or withdrawn by whoever caused it, since that kind can never be Discarded. Not to be confused with an Import Draft, which is the unconfirmed state of an import.
_Avoid_: draft, pending transaction, voice note, unconfirmed transaction, suggestion

**Approve**:
The one tap that turns a Draft Transaction into a Transaction through the same rules the form applies — Wallet and Category types, Recurring pins, warnings — and removes the Draft Transaction. A Draft Transaction that cannot be saved as it stands (a missing or rejected field) opens pre-filled in the Transaction form instead, where the Field Errors point at what is left.
_Avoid_: confirm, save, accept, promote

**Discard**:
The removal of a Draft Transaction without creating anything. Nothing it referred to changes. Only what the Account's own Assistant wrote can be Discarded: a mirrored Draft Transaction has no Discard.
_Avoid_: delete, reject, cancel

**Assistant Settings**:
What an Account configures so its Assistant can run: a provider chosen from a fixed list (Anthropic, OpenRouter, Google Gemini), its Assistant Key, and a model picked from that provider's list or typed by id. One setting per Account: switching provider replaces the key and resets the model to the provider's default. An Account without Assistant Settings has no Assistant. Quality is the user's choice: the app vets only that the chosen model can call tools.
_Avoid_: AI settings, LLM config, provider config

**Assistant Key**:
The provider key inside the Assistant Settings, set and removed in Settings. It is write-only: once stored it is never shown again beyond its last characters, never leaves the server, and travels in no Backup, Export or log.
_Avoid_: API key, token, credential, secret

### Backup and recovery

**Backup**:
A multi-sheet .xlsx exported on demand from Settings carrying the Account's whole data state: Transactions including Opening Balances, Wallets, Categories, Recurring Costs and Recurring Incomes, skips, and every Recurring link of every Transaction with the Occurrence it pays. Entities are keyed by name (the restore path rebuilds by name), with the original database ids carried alongside for reference; a Recurring link names its Transaction by that row's id, a key inside the file only. Unlike an Export it is unfiltered and complete, and it is downloaded to wherever the user wants — the app's off-site safety net.
_Avoid_: export all, full export, dump, snapshot

**Restore**:
The Settings action that replaces the Account's current data — Transactions, Wallets, Categories, Recurring definitions, skips — with a Backup file's contents in one atomic all-or-nothing step: a rollback to the point in time the Backup was exported. Guarded by a two-step confirmation that first offers a fresh Backup of the current state. Restore is deliberately not an Import: Import merges and dedupes, Restore replaces. A Backup whose origin marker does not match the signed-in Account warns before proceeding (restoring into a fresh Account is a legitimate migration path).
_Avoid_: re-import, import a backup, rollback

**Undo**:
The 10-second window after deleting a Transaction, a Frozen Wallet or a frozen Recurring definition in which that deletion can be reversed: one stack of up to three toasts (newest first) sits at the bottom of the screen on every tab, each naming what was deleted and running its own countdown, and tapping Undo re-creates the very same entity — same id; for a Transaction every Recurring link on the Occurrence it paid, for a Wallet or definition still frozen — through a dedicated endpoint. If one of those Occurrences was already paid by another Transaction in the meantime, or the deleted Wallet's or definition's name was taken, the undo fails as a whole with a specific message rather than silently re-linking, renaming, or restoring only some of the links. The window is client-enforced and dies with the session.
_Avoid_: undo history, redo, soft delete, trash

### Forms

**Field Error**:
A client-side validation message attached to one form field and shown inline beneath it. It appears only when a Save attempt fails, and updates only on the next Save attempt — never while typing. Server rejections (a name that already exists, a Transfer link whose pair no longer qualifies) are not Field Errors: they surface as the form's error banner (ADR-0029).
_Avoid_: validation message, inline error, form error

**Amount Input**:
The way money is typed into a form field: a decimal number tolerant of both separators — the last `.` or `,` is the decimal point, earlier ones are thousands groupings, and a lone separator followed by exactly three digits is a thousands grouping, so 17.5, 17,5, 2,002.01, and 1.000.420,45 all parse. Display follows the Account's Locale (it-IT: 1.000,42 while editing), while storage, the wire format, and Export/Backup stay US-canonical (1,000,420.45); the parser is locale-independent and is kept as-is then (ADR-0029).
_Avoid_: money field, currency input, amount field

**Locale**:
The Account's display language, stored on the Account and served by the API so every client — web and Android — formats identically. Auto-detected once from the browser/device locale at first load (`it`/`it-IT` for Italian, `en` otherwise, existing Accounts included), changeable in Settings. It drives number and date formatting and, where translated, UI strings; wire formats and exported files are unaffected.
_Avoid_: language setting, regional format, i18n setting

## Rules

- The only supported currency is EUR.
- Cash Wallets may go negative, but any write that would do so shows a warning. Checking, Credit Card, and Contact Wallets can go negative without a warning.
- Contact Wallets move money via Transfers and as the Wallet of an Expense (consumption the contact paid for); never as the Wallet of an Income.
- Wallet names are unique per Account, case-insensitively. A Wallet's name can be edited after creation; its type cannot.
- A Wallet can only be frozen when its balance is exactly €0.
- A Frozen Wallet can be unfrozen at any time: its balance is always exactly €0 while frozen.
- A Frozen Wallet with no Transaction — none as its Wallet, none as a Transfer leg, no Opening Balance — can be deleted; a Frozen Wallet with any Transaction stays frozen. Contact Wallets follow the same rule. An active Wallet is never deleted: freeze first.
- A Place is attached to a Geographic Location by a name-search pick or a tap on the Google map; a coordinates-only pick (Leaflet tap, GPS), an import, or removing the Location clears it.
- An import row is a Duplicate when date, amount, type, wallet(s), category, and description all match an existing Transaction or an earlier row of the same file; a blank description matches a missing one.
- Searching the ledger matches Transactions whose Description contains the needle, case-insensitively (accents must match exactly), combined with any other filters.
- The ledger can be filtered by Transaction type — Expense, Income, Transfer or Opening Balance; none chosen shows every type — and by Category, where the choice is every Category, one Category, or Uncategorized. The two never contradict each other: a chosen type leaves only the Categories of that type to choose from, and none at all for Transfer and Opening Balance; a chosen Category leaves only its own type to choose from, and Uncategorized only Expense and Income.
- Transaction dates are stored as UTC timestamps; months and years for reporting are bucketed in Europe/Rome, the app's single fixed timezone.
- Recurring Costs and Recurring Incomes carry no Wallet and no Category: the Wallet and Category of a linked Transaction are chosen at Transaction creation time.
- A Transaction may carry several Recurring links, each paying exactly one Occurrence: the oldest Unpaid one of its definition at link time — never a Skipped one; un-skipping comes first — pinned then and never reassigned by later date edits. Links made in one save resolve in the order listed, so the same definition twice pays its next two Occurrences. An Expense links Recurring Costs, an Income Recurring Incomes. A Transfer links only when its legs are exactly one own Wallet and one Contact Wallet, and the direction picks the kind: from a Contact Wallet Recurring Incomes (money in), to a Contact Wallet Recurring Costs (money out); Own↔own and Contact↔Contact Transfers never carry a link. All the links of one Transaction are that one kind. Removing a link frees its Occurrence alone, deleting the Transaction frees them all, and the links an edit removes are freed before the ones it adds resolve. A save is all or nothing: one link that cannot be made — a frozen or missing definition, the wrong kind, a Transfer that carries none — refuses the whole save with a rule error naming the problem and the definition it is about, and no link is ever severed silently (ADR-0027, ADR-0041). In an edit, the links the save keeps stay first and in their order, the ones it adds follow.
- Recurring Cost names are unique per Account, case-insensitively; Recurring Income names are unique the same way.
- Freezing a Recurring Cost replaces the old delete: it keeps the definition in the database, all links to Transactions intact, but removes its Unpaid and Skipped Occurrences and stops generating new ones. A frozen Recurring Cost is read-only and shown in a collapsed Frozen Recurring section. Unfreezing restores editability and resumes Occurrence generation on the natural cycle from the original start date. Freezing a Recurring Income mirrors the same contract. There is no separate "delete that severs links" action — manually unlinking individual Transactions is the only way to sever a link.
- A Recurring definition can be frozen at any time regardless of unpaid Occurrences: the freeze itself cleans up all Unpaid and Skipped Occurrences, leaving a clean slate.
- A frozen Recurring definition can be unfrozen at any time. If its name collides with an active definition (case-insensitively), the unfreeze is rejected.
- A frozen Recurring definition with no linked Transaction can be deleted; one with any linked Transaction stays frozen, and a delete never severs a link. An active definition is never deleted: freeze first.
- Deleting a Wallet or a Recurring definition is a single tap followed by an Undo window, like deleting a Transaction (ADR-0031): Undo brings back the same entity, still frozen; it fails only when its name was taken in the meantime. One Undo stack serves every kind, on every tab.
- The Budget excludes a frozen definition from months whose first post-freeze Occurrence would have fallen on or after the freeze date. Months before the freeze date are unaffected.
- A skip is anchored to its Occurrence's period — the month for a monthly definition, the year for a yearly one, the date itself for daily and weekly ones — and travels with the Occurrence: editing the definition never drops it, and changing the interval unit maps the period along (a skipped month becomes its year, a skipped year becomes its month). A skip whose period holds no Occurrence lies dormant; only un-skipping removes it.
- Occurrences and Backlog are always derived from the definition; editing interval or start date reshapes only the derived future.
- A Recurring definition never carries a due-day or due-date override (ADR-0024): every Occurrence is due on its own date, the definition's only date is the start date, and one left empty at creation is set to the creation day.
- The Budget is always derived, never stored: editing a Recurring definition, a Transaction, or a link recomputes Monthly Spendable, Daily Allowance, and Spendable Today retroactively from the 1st of the month.
- Monthly Spendable counts Occurrences by due date, paid or not — Skipped ones never count; Expenses linked to a Recurring Cost never drain Spendable Today, and one-off Incomes never fill it.
- Each month's Budget starts fresh at 0; Spendable Today may go negative within the month and is displayed as 0 until future accruals repay it.
- Remaining Monthly Spendable is the Monthly Spendable minus the Discretionary Expenses dated from the 1st through today; it may be negative, and a future-dated Discretionary Expense reduces it only once its date arrives.
- Monthly Savings is a month's Monthly Spendable minus all of its Discretionary Expenses, signed; it is derived, never stored, and a month in which no Occurrence was due still has one — minus its Discretionary Expenses.
- Imports never set the link.
- An Export never carries the link either: an exported row has no Recurring link and no Place — coordinates only — and Opening Balance Transactions are not exported.
- All data is scoped to its owning Account; foreign data gets a 403.
- A Draft Transaction counts toward nothing: no Balance, Net Worth, Budget or dashboard figure, and no Export, Backup or Restore carries it. Approve creates the Transaction through the same rules as the form — a rejected Draft opens pre-filled in the form instead — and removes the Draft in the same step; a Draft is never approved twice. Discard has no Undo. Drafts never expire.
- A Draft Transaction lists the Recurring definitions its Transaction is meant to pay, in order and with no Occurrence pinned; the same definition may be listed more than once. Each must be the Account's own; nothing else is judged until Approve, which turns each into a Recurring link in the order listed — paying what is oldest Unpaid at that moment, not when the Draft was written — or refuses the whole and leaves the Draft as it was (ADR-0041).
- The Assistant never creates, edits or deletes a Transaction, a Wallet or a Category; it is given only the Account's Wallet, Category and Recurring names and writes only Draft Transactions, so nothing it writes reaches another Account before an Approve. It corrects or discards only the Draft Transactions of the open conversation, which no client or server stores.
- An Assistant Key is stored encrypted, per Account, and is never returned by the API, written to a file or logged. The provider is always one of the fixed list; the app never calls a user-entered endpoint.
- The model list of a provider comes from the provider itself (Anthropic's from the fixed table), kept to what can call tools where the provider says so; the stored Assistant Key is sent only to the provider it was entered for, and a key not yet saved may be sent along once, in a request header, to list before Save. Asking for the Assistant without Assistant Settings, or for a listing without the key it needs, is a 409.
- The Assistant is bounded per Account on the server (ADR-0035): 30 turns per hour (the next is a 429 naming the wait), 8 tool steps per turn (then the model is asked for its answer with no further tools) and 30 seconds per turn (then the reply says the Assistant gave up). A provider that rejects the Assistant Key gets one reply pointing at Assistant Settings and no retry; a busy provider (429/503, or Anthropic's 529) is retried once after the delay it announced when that fits the turn, otherwise the reply names the seconds to wait; a model that never calls a tool gets the reply that it cannot drive the Assistant and writes no Draft. These replies are in the Locale and are ordinary assistant lines of a 200 turn.
- An equal split gives everyone the same Share, floored to the cent; the leftover cents go one each to the people it was for, in the order the form lists them, so the Shares always sum to the amount.
- A Shared Expense paid in another currency is entered as the euro amount that left the payer's Wallet.
- When a Contact Wallet paid, the Shared Expense form asks only for the user's own Share: what other people owe the one who paid is not the user's to record.
- A mirrored Draft Transaction can only be Approved or left pending — never Discarded. Whoever disagrees with it talks to the person who entered it, and that person corrects or deletes what they entered: a pending Draft then changes or disappears by itself, and an Approved one is followed by a Draft proposing the correction or the removal, which again can only be Approved. A correction proposes a new amount or date and, where the pair carries a Description (a Share, an Expense on the Contact Wallet), a Description edited after Approve; a Transfer typed by hand never proposes its Description. Approving it changes the Transaction in place, so the Category, Geographic Location and Recurring links its Account set on it stay — the Draft lists the definition of every one of them, as they are now even if they changed while it waited, and none is ever the other person's: a mirrored Draft Transaction arrives with no Recurring definition, and listing them is its receiver's — and so does its Description unless the correction carries a new one. Undo of a deleted mirrored Transaction brings back its pair, or its pending Draft — only while the link it was deleted from still holds; after a cut, even if the two link again, it comes back an ordinary Transaction. Nothing another Account does ever changes a Transaction.
- There is no balance of a Shared Expense or of a set of people: what two people owe each other is the Balance of the Contact Wallet each holds for the other. A repayment is an ordinary Transfer.
- Every Transaction an Account records on a Contact Wallet that carries a Contact link — a Transfer or an Expense — is mirrored. A Transfer the Shared Expense form wrote arrives as an Expense of that Share on the receiver's Contact Wallet, with the date, the amount and the Description, and the Category left to choose. An Expense on the Contact Wallet — the contact paid — arrives as a Transfer to the receiver's Contact Wallet with the Description, and the Wallet that paid left to choose. A Transfer typed by hand arrives with its date and amount only, and the receiver picks their own Wallet. Category and Geographic Location never travel, and a receiver learns nothing about the other people a Shared Expense was for.
- The ledger shows no difference between a Transfer the Shared Expense form wrote and one typed by hand; the app remembers which it was only to mirror it the right way.
- A mirrored Draft Transaction, once Approved, is the other half of the Transaction it mirrors: it is never mirrored back, and an edit or deletion by either Account is proposed to the other. Mirroring starts when the Contact link is made: Transactions recorded on the Contact Wallet before that stay private, are never proposed, and the two Balances are never compared or aligned.
- Nothing detects the same Shared Expense recorded by both people: whoever entered the second one deletes it.
- An Account sees of another's ledger one thing only: whether that Account's side of a mirrored Transaction is pending or Approved. The other person is shown by the name typed on the invitation, never by the Account's email.
- What another Account does shows up in an open app at once, without a reload: a Draft Transaction that arrives, changes or goes, a Contact link made or cut, a side turning Approved. The app is only told that something changed, never what; it then reads its own data as usual. A closed app learns nothing until it is opened.
- The Draft Transactions the Assistant writes for one Shared Expense are one bundle, Approved or Discarded whole, never in part, with the paying Wallet and the Category chosen once. A bundle that cannot be saved as it stands opens the Shared Expense form pre-filled. Nothing is mirrored before that Approve.
- The Account that opens an invitation picks one of its Contact Wallets or types a name, which creates one; an existing Contact Wallet is never matched by name silently.
- An invitation works once and can be revoked while nobody has opened it; a Contact Wallet has at most one pending, and creating another replaces it. Only an active Contact Wallet that carries no Contact link can be invited from or picked, and freezing a Contact Wallet revokes its pending invitation. An Account cannot open its own invitation, and two Accounts have at most one Contact link between them.
- Each side of a Contact link sees the other person under one name: the Account that opened the invitation, the name the inviter typed on it; the inviter, the name of its own Contact Wallet. Nothing the opener types crosses back.
- Cutting a Contact link drops the pending mirrored Draft Transactions between the two Accounts, in both directions; Approved Transactions and both Contact Wallets stay. Deleting a linked Contact Wallet, or the Account, cuts its Contact links the same way: a linked Frozen Contact Wallet is not refused Delete, since having no Transaction it loses nothing, and its Undo brings it back unlinked. After any end, the two Accounts can link again only with a new invitation, and mirroring starts again from that moment.
- A Restore brings back each Recurring link on the Occurrence the Backup says it paid; it never resolves a pin again. A Backup that pays one Occurrence twice, whose link names a Transaction or a Recurring definition the file does not hold, or whose link is of a kind its Transaction cannot carry — a Recurring Cost on an Income, a link on a Transfer between two own Wallets or on an Opening Balance — is refused as a whole. A Backup taken when a Transaction had one link at most still restores (ADR-0030, ADR-0041).
- A Backup carries no Contact link. A Restore cuts every Contact link of the Account; linking again takes a new invitation.

## Non-goals

- Email verification: signups are trusted without a confirmation email — identity proof is the password itself, a password reset, or Google's verified email
- Auto-generated transactions: the app never creates them — Recurring Costs and Recurring Incomes are tracking-only
- Multi-currency
- Bank sync via GoCardless (deferred to a later milestone)
- Groups: there is no shared space several Accounts see — only Contact links, each between two
- Recording what two other people owe each other, and simplified debts: a debt is always between the user and one Contact Wallet
- Splits by percentage or by parts: a Share is equal or typed
- Notifications of any kind — push, browser or email: what others did is seen in the open app, and nowhere else
