# Changelog

All notable changes to Budjetame. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versioning is
[SemVer](https://semver.org/). Each release is a `vX.Y.Z` tag, recorded
here and on GitHub Releases.

## [Unreleased]

## [v1.17.0] — 2026-12-19

### Security

- **An undo can only bring back an id the server gave out** (ADR-0031,
  ADR-0034): undoing a Transaction, Wallet or Recurring definition with
  an id no row ever had answers 403. Accepting it let any Account put a
  row at the top of the id range, after which no Account could record
  anything; the id sequence is also no longer moved back after an undo.
- **An email nobody proved cannot keep its password once its owner
  arrives** (ADR-0021, amended): registration takes the email on trust,
  so the first Google sign-in of such an Account drops its password,
  signs out every session opened with it, cuts its Contact links and
  open invitations and removes its Assistant Settings. The owner sets a password
  again with a reset email, which proves the email — from then on both
  doors work, as before. Existing password Accounts count as unproven.
- **A password reset signs out every earlier session** of the Account,
  and asking for a new reset link withdraws the one sent before.
- **The auth doors are metered**: wrong passwords per email and per
  address, registrations per address, reset emails per mailbox and reset
  requests per address. Past a limit the answer is 429 with
  `Retry-After` (a reset email past its limit is silently not sent). The
  limits are `BUDJETAME_AUTH_*` settings; the backend image now reads the
  visitor's address from Caddy.
- **A password longer than 72 bytes is refused** at registration and
  reset (422) and is a wrong password at sign-in, instead of a 500 that
  also told a known email from an unknown one.

### Changed

- **Google loads only after you choose it** (GDPR/ePrivacy): the auth
  screen shows our own "Continue with Google" button, and Google's script
  is fetched only on its click — a visitor who signs in with a password
  no longer tells Google of the visit. Google's own button then takes its
  place for the second click.
- **The privacy notice is rewritten, in English and Italian** (GDPR art.
  13): who the controller is, each purpose with its legal basis, who
  receives data (hosting, email delivery, Google, the Assistant's
  provider, map tiles), transfers outside the EU, how long each thing is
  kept, and your rights. `/privacy.html` and `/privacy.it.html`.
- **Server logs are capped** on the deployed stack: three 10 MB files per
  service, the oldest overwritten — the notice's retention statement for
  logs. Before, Docker kept every line for the life of the container.
- **The privacy notice is linked where the data starts** (GDPR art.
  12–13): the auth screen links it — in sign-up mode as "By creating an
  account you confirm you have read the Privacy Policy" — and Settings
  keeps a permanent link. It opens the notice of your language in a new
  tab.

### Fixed

- **Modals hold the keyboard focus** (WCAG 2.4.3, 4.1.2): opening a modal
  moves the focus into it, Tab and Shift+Tab stay inside the topmost
  modal, and closing returns the focus to the control that opened it.
  With modals stacked, Escape and Tab now always answer for the topmost
  one, also after the form below re-rendered.
- **A bottom-nav button keeps the focus when activated** (WCAG 2.4.3):
  switching tabs dropped the focus wherever it was; now only a control
  inside the tab being left loses it. The nav has a name, and the active
  tab is marked as the current page for screen readers.
- **The page says which language it is in** (WCAG 3.1.1): `<html lang>`
  follows the Language instead of always saying English, and the sign-in
  screen opens in Italian on an Italian browser.
- **The undo countdown can be paused** (WCAG 2.2.1, 4.1.3): a toast does
  not expire while the pointer or the keyboard focus is on it, and
  resumes with the time it had left. The seconds are no longer read out
  every second by a screen reader, and the toast stack is a named region.
- **A map point can be picked without a pointer** (WCAG 2.1.1): the
  OpenStreetMap picker has a "Use the map centre" button under the map;
  the arrow keys move the map.
- **The trend chart's bars are announced** (WCAG 4.1.2): the chart was
  an image to screen readers, which hid its month buttons; it is now a
  named group.
- **A refused Google sign-in is said** on the auth screen instead of
  leaving it unchanged; so is a Google script that could not load.
- **The Italian app no longer falls back to English** (WCAG 3.1.2): the
  whole Import screen, the "None" option and the "＋ Add …" entry of every
  Wallet, Category and Recurring select, the Wallet and Transaction
  dialogs' names, the Google map picker's texts, "Every month" on the
  Recurring lists and "Opening balance" on the ledger are now said in
  the Language. The import template's column names stay English, marked
  as such.
- **Errors and state changes are announced** (WCAG 4.1.3): a form's or
  screen's error banner (a refused save, a failed load, a restore
  warning) is now an alert, and "reset link sent", "restoring", "restore
  complete", "imported" and the Assistant's "listening" / "dictation did
  not work" are statuses, so a screen reader says them when they appear.
- **The import file input has a name** (WCAG 1.3.1, 4.1.2), and the Google
  map picker's search box too.
- **A Preview row's button is named by what it shows** (WCAG 2.5.3): its
  label "Edit row N" hid the row's date, type, amount, status and problem
  from screen readers; the button now reads all of it, then "edit row N".

## [v1.16.0] — 2026-12-07

### Added

- **One Transaction pays several Occurrences** (#165, ADR-0041): the
  Transaction form's Recurring select is now a list of link rows, with
  "Add another" and a remove button per row. An Expense, an Income, or a
  Transfer between one of your Wallets and a Contact Wallet can pay
  several Recurring Costs or Recurring Incomes at once, or the same one
  several times — each row pays one more Occurrence, the oldest Unpaid
  first. A link already saved is fixed on its Occurrence: remove it and
  add another to change it. A save is all or nothing, and a link that
  cannot be made is said under the rows, by the name of its definition —
  frozen, of the other kind, or no longer there. A ledger row names every
  Recurring definition it pays, and the ledger filtered by a definition
  lists the Transaction under each one.
- **A Draft Transaction lists several Recurring definitions** (#167,
  ADR-0041): opened in the form, a Draft shows one link row per
  definition, and Approve — one tap or the form's Save — links them all,
  each paying its oldest Unpaid Occurrence at that moment, in order, or
  refuses the whole and keeps the Draft. A Draft that arrives from a
  linked person leaves the links to you; one proposing a correction to a
  Transaction of yours shows every link that Transaction has — also
  the ones you add or remove while it waits — and approving it keeps
  them on their Occurrences.
- **A Backup holds every Recurring link** (#169, ADR-0041): the workbook
  has a Links sheet, one row per link — the Transaction's id, the kind,
  the definition name, the Occurrence date — so a Restore brings back
  exactly which Occurrences were Paid, also for a Transaction that pays
  several. The Transactions sheet no longer has its three link columns;
  a Backup taken before this change still restores. A Restore refuses,
  changing nothing, a Backup that pays one Occurrence twice, whose
  link names a Transaction or a definition the file does not hold, or
  whose link is of a kind its Transaction cannot carry (a Recurring Cost
  on an Income, any link on a Transfer between two of your own Wallets
  or on an Opening Balance), and says which. The ledger Export and the
  Import are unchanged.
- **Each link row says the Occurrence it will pay** (#166, ADR-0041): the
  same Recurring definition picked in several rows shows its consecutive
  Unpaid Occurrences, Skipped ones stepped over, and removing a row —
  or a saved link, whose Occurrence is then free again — updates the
  rows after it. Changing the type or the Transfer Wallets of a new
  Transaction so that it pays the other kind of Recurring clears the
  rows and says under the field how many links were removed.
  New read: `GET /recurring-costs/{id}/next-unpaid-occurrences` (and
  `/recurring-incomes/…`) `?count=N&freed_link_id=…` answers the dates
  the next N new links would pay.
- **Undo brings back every Recurring link** (#170, ADR-0031): undoing the
  delete of a Transaction that paid several Occurrences returns it with
  each link on the Occurrence it paid, in the same order. If one of them
  was paid by another Transaction in the meantime, the undo fails as a
  whole and the toast says which one — the definition and the date —
  now in the app's Language, like every other rule an undo can meet. A
  replay naming one Occurrence twice is refused
  (`transaction.link_occurrence_twice`). Undo is still the undo of a
  delete: there is no undo of an edit.
- **The Assistant proposes several Recurring links** (#168, ADR-0041):
  "Chiara paid me 200 for internet and gas" gives one Draft Transaction —
  a Transfer from Chiara's Contact Wallet — listing both Recurring
  Incomes in the order said, instead of one definition or two Drafts;
  the same definition named twice ("two months of rent") is listed
  twice. The Assistant now also links a Transfer with a Contact Wallet,
  Recurring Costs when the money goes to the person and Recurring
  Incomes when it comes from them, and is told what to change when a
  definition is of the other kind, frozen or not the Account's. A
  correction of another field of a Draft keeps every link it has.

### Changed

- **Breaking — the Transaction API carries a list of Recurring links**
  (#165, ADR-0041), with no legacy fields: `recurring_cost_id`,
  `recurring_income_id` and `occurrence_date` are gone from the
  Transaction response, from `POST` and `PATCH /transactions` and from
  `POST /transactions/undo`. A response has `links`, in order, each
  `{id, kind, definition_id, occurrence_date}`. A write sends the
  complete ordered `links` the Transaction should end with, each entry
  either `{link_id}` (an existing link, pin kept) or `{definition_id}` (a
  new link, resolved); the kind is never sent. On `POST`, `links` left
  out is no links; on `PATCH`, `links` left out keeps the stored links
  and an empty list removes them. A response lists the links an edit
  kept first, then the ones it added. Undo sends the links back as it
  received them. A link that cannot be made refuses the write with a
  rule `code` and, where it is about one definition, `params.name` (and
  `params.date`, an ISO day, for an Occurrence): 422, or 403 with
  `transaction.recurring_cost_not_found` /
  `transaction.recurring_income_not_found` for a definition that is not
  the Account's; a link id listed twice is
  `transaction.link_listed_twice`. The Android app must be updated with
  the server.
- **Breaking — the Draft Transaction API carries a list of Recurring
  definitions** (#167, ADR-0041), with no legacy fields:
  `recurring_cost_id` and `recurring_income_id` are gone from the Draft
  response and from `POST` and `PATCH /draft-transactions`. Both carry
  `links`, in order, each `{kind, definition_id}` with `kind` `cost` or
  `income` — a Draft may have no type yet to tell the kind — and no
  Occurrence. On `PATCH`, `links` is the whole list: left out it keeps
  the stored one, empty or null clears it. Every listed definition must
  be the Account's own (403); whether it can be linked is judged at
  Approve. Existing Drafts are migrated (0027).
- **Deploys wait for the tests**: CD (dev) and CD (release) run CI first
  and build only when it passes. A push to `dev` that touches only root
  Markdown or `docs/` no longer redeploys, and CI runs once per change —
  on pull requests, on `main`, and inside the CD workflows — instead of on
  every push. A branch with no pull request is no longer tested by CI
  (`docs/deploy-oracle.md`).
- **Recurring links are stored in their own relation** (#164, ADR-0041):
  nothing changes on screen or in the API. A link was three columns of
  the Transaction; it is now a row of `recurring_links` — the
  Transaction, one Recurring Cost or Recurring Income, the pinned
  Occurrence date — so that a Transaction can later carry several
  (#163). Migration `0026` copies every existing link with its pin and
  drops the columns; "one payer per Occurrence" is still enforced by the
  database, per kind. Its downgrade restores the columns and keeps one
  link per Transaction.

## [v1.15.0] — 2026-12-04

### Added

- **Every ledger rule names itself** (#152): a refusal by a Transaction
  rule — a Category of the wrong type, a Frozen Wallet, a Transfer's
  legs, a recurring link — now answers `{"detail","code","params"}` like
  the Shared Expense and Contact link rules, on every Transaction, Draft,
  Shared Expense and bundle route. The Shared Expense form, the
  Assistant's Shared Expense card and the Approve of a correction say it
  from the catalog in English and Italian (`rule.transaction.*`,
  `rule.draft.*_required`) instead of a generic message.
  `GET /draft-transactions` rows gain `bundle_kind` (`shared_expense`,
  `mirror` or null): what the Drafts sharing a `bundle_key` are about.
- **The Assistant records a Shared Expense** (#161, ADR-0040). "I paid 60
  for dinner with Chicca and Marco" becomes the Draft Transactions the
  Shared Expense form would write — your Share as an Expense and a
  Transfer to each Contact Wallet, split equally unless you say amounts,
  or, when a contact paid, one Expense of your Share on their Contact
  Wallet — pinned as one card ("Shared expense" / "Spesa condivisa") that
  lists the lines and asks once for the Wallet you paid with and the
  Category of your Share, with one Approve and one Discard for the whole.
  Approve writes every Transaction or none, through the form's own Save,
  and only then mirrors the lines on linked Contact Wallets; a card that
  cannot be saved (a person still to choose, a frozen Wallet) opens the
  Shared Expense form pre-filled. A name on more than one Contact Wallet
  leaves that person open and makes the Assistant ask its one question;
  a correction rewrites the whole Shared Expense. New Assistant tools
  `write_shared_expense_drafts` / `discard_shared_expense_drafts`; new
  routes `POST /draft-transactions/bundles/{key}/approve` (answers like
  `POST /shared-expenses`) and `DELETE /draft-transactions/bundles/{key}`;
  a line of such a bundle is refused alone by the single Draft Approve and
  Discard (`draft.in_bundle`).
- **Correcting or deleting a mirrored Transaction reaches the other side**
  (#158, ADR-0039). While the other person's mirror is still a Draft, an
  edit of the amount, the date or — when it travelled — the Description
  updates that Draft in place, and a deletion removes it. Once they
  Approved, nothing of theirs changes: an edit of the amount or date —
  or of the Description of a Share or of what a contact paid for you —
  pins a correction for them ("Ame corrected this transaction…" / "Ame ha
  corretto questa transazione…") and a deletion a removal, both without
  Edit or Discard; Approve changes their Transaction in place — keeping
  their Category, Geographic Location and Recurring link, and their
  Description unless the correction carries a new one — or removes it. Either half can start a correction, a further edit
  updates the pending one, and editing back withdraws it. Your
  Transaction reads "Your change: pending on their side" ("La tua
  modifica: in attesa dall'altra parte") until they Approve. Undo of a
  deleted mirrored Transaction brings back the pair, or the pending
  Draft; deleting one of two identical entries takes back only its own
  mirror. Undo trusts the key it is sent only for the Transaction that
  held it and over the link it was deleted from: after a cut and a new
  link, or with a key the server never gave that Transaction, it comes
  back an ordinary Transaction proposed to nobody (new table
  `deleted_mirrors`, migration 0025). Every such write signals the other Account's open app.
  `TransactionOut` and the Undo request carry `mirror_key`; new route
  `POST /draft-transactions/{id}/approve-change` (answers the changed
  Transaction, or `[]` after a removal); `mirror_state` gains
  `change_pending`; new rule codes `draft.is_change`,
  `draft.not_a_change`.
- **Every end of a Contact link leaves nothing dangling** (#160,
  ADR-0040): deleting a linked Contact Wallet, deleting your Account and
  a Restore each cut the link like "Cut link" does — the pending mirrored
  Drafts between the two of you disappear on both sides, Approved
  Transactions and the other person's Contact Wallet stay, and their open
  app re-reads at once. A linked Frozen Contact Wallet is deleted like any
  other (it has no Transaction to lose); its Undo brings it back
  unlinked. A Backup carries no link, so after a Restore your Contact
  Wallets come back unlinked. After any end, a new invitation links the
  two Contact Wallets again and mirroring starts from that moment.
- **A Share reaches a linked person as an Expense with its Description**
  (#157, ADR-0040). When you save a Shared Expense you paid, each
  Contact Wallet that carries a Contact link proposes that person a Draft
  Expense of their Share on their Contact Wallet for you, with the date
  and the Description; the Category is theirs to choose, and nothing
  says who else it was for or what the total was. Its form keeps the
  type, amount, date and Wallet and leaves the Category open ("Choose
  your category for this share, then save." / "Scegli la tua categoria
  per questa quota, poi salva."). After their Approve, their Contact
  Wallet's Balance is the negative of yours. A Contact Wallet with no
  link gets nothing, and Save still succeeds; a Transfer typed by hand
  still arrives as a Transfer with its date and amount only. When a
  Contact Wallet paid, its Expense is mirrored like one typed by hand —
  a Transfer to their Contact Wallet for you, with the Description.
  `POST /shared-expenses` now signals the linked people it reached.
- **Shared Expense: Shares typed one by one, and a Contact Wallet that
  paid** (#154, ADR-0040). "By amount" ("Per importo") lets you type each
  person's Share, leaving empty whoever it was not for; Save is refused
  with a Field Error unless they sum exactly to the amount, and the form
  shows what is left to assign. "Paid by" ("Pagata da") lists you and your
  active Contact Wallets: with a Contact Wallet as payer the form asks only
  for your own Share and its Category — no paying Wallet, no list of other
  people — and Save writes exactly one Expense of your Share on that
  Contact Wallet, whose Balance goes down by it. Switching "Paid by" back
  to you finds the full form as you left it. `POST /shared-expenses` takes
  `my_share` + `contact_shares` (typed) or `paid_by_wallet_id` (a contact
  paid); new rule codes `shared_expense.shares_sum` and
  `shared_expense.payer_not_contact`.
- **What another Account does shows up in the open app at once** (#159,
  ADR-0040): when the person on the other side of a Contact link opens
  your invitation or cuts the link, your open app re-reads its data
  without a reload — the Wallet turns "Linked with …", or stops being
  so. The signed-in web app holds one stream, `GET /changes`
  (Server-Sent Events, bearer-authenticated), whose only event is a bare
  `changed`: it never says what changed, the app re-reads its own data
  as after a write of its own (ADR-0022), and a closed app learns
  nothing until it is opened. The stream reconnects on its own and
  re-reads once when it is back. Nothing is shown for it and there is no
  new string. Deleting a linked Wallet or an Account and a Restore
  signal too (#160).
- **Shared Expense: "Split with others" on an Expense** (#153,
  ADR-0040): a switch under the Transaction form's three types, shown on
  an Expense ("Dividi con altri"), enters something paid for several
  people in one go — the date, the amount, a Description, the Wallet paid
  with, the Contact Wallets it was also for and whether you are included,
  with the Category of your own Share ("Quota"). People are added one by
  one: up to five one-tap suggestions — the Contact Wallets you shared
  with lately first — or a search by name, and each one added shows as a
  chip with their Share and a × to take them out, so with many Contact
  Wallets the ones in stay in sight. The split is equal, to the cent: each
  Share floored, the leftover cents one each in the order the form lists
  the people, you first, shown beside each name before Save. Save writes
  ordinary Transactions, all or nothing — an Expense for your Share on
  the paying Wallet and a Transfer from it to each Contact Wallet added —
  and stores nothing else: each is then edited, deleted and undone like
  any other. An amount too small to give everyone a cent, no Contact
  Wallet added or no paying Wallet is a Field Error; Frozen Wallets are
  not offered; the Cash-negative warning is the Transaction form's. The
  switch is offered for a new Transaction only, never while editing one
  or completing a Draft. Served by the new `POST /shared-expenses`, whose
  rule errors carry a stable `code` (and `params`) beside the English
  `detail`, which the web app says from its catalog in English and
  Italian. Web only for now.
- **Contact links: tie a Contact Wallet to the one a friend keeps for
  you** (#155, ADR-0040): a Contact Wallet's modal has a Contact link
  section. "Create invitation link" asks for the name you go by — the
  other person sees that name, never your email — and shows a link to
  copy and send; it works once, and can be revoked until someone opens
  it. Whoever opens `/join?invite=…` signs in or registers first and
  lands back on the invitation, sees your name, and picks one of their
  Contact Wallets or types a name that creates one (prefilled with
  yours). Nothing is matched by name: a typed name one of their Wallets
  already has is refused, and the Wallet is picked from the list
  instead. A linked Contact Wallet reads "Linked with …" on the Wallets
  screen and in its modal, on both sides, and either side can cut the
  link; both keep their Wallets and Transactions. A Contact Wallet
  carries at most one link and two Accounts at most one between them; a
  Frozen Wallet can neither invite nor be picked, and freezing revokes a
  pending invitation; your own invitation is refused. Linking mirrors
  nothing yet. Refusals are shown in English or Italian from the code
  the server names the rule with (`{"detail","code","params"}` on a
  422). New endpoints: `POST`/`DELETE /wallets/{id}/invitation`,
  `DELETE /wallets/{id}/link`, `GET /invitations/{token}`,
  `POST /invitations/{token}/accept`; `GET /wallets` rows gain `linked`,
  `linked_name` and `invitation`. Web only for now.
- **Mirroring: what you record on a linked Contact Wallet reaches the
  other person as a Draft** (#156, ADR-0039, ADR-0040): a Transfer typed
  by hand to or from a linked Contact Wallet is proposed to the other
  Account as a Draft Transfer in the opposite sense, with its date and
  amount only; an Expense on it — they paid for you — as a Draft Transfer
  to the Contact Wallet they keep for you, with its Description. Category
  and Geographic Location never travel. The Draft is pinned with the
  Assistant's, says who recorded it, and has no Discard: they pick their
  own Wallet and Approve, or it stays pending (`DELETE` answers 422
  `draft.no_discard`; its type, amount, date and Contact Wallet cannot be
  changed, `draft.fixed_by_mirror`). Once Approved it is the other half
  of your Transaction and is never mirrored back. Your Transaction shows
  "Their side: pending" or "Their side: approved", and nothing else of
  their ledger. Only what is recorded after the link was made is
  proposed; imports are not; a Transfer between two Contact Wallets is
  not; a Draft your own Assistant wrote is mirrored only when you
  Approve it. Cutting the link removes the pending Drafts on both sides
  and leaves every Approved Transaction. Editing or deleting a mirrored
  Transaction is not carried over yet, except that a still-pending Draft
  goes with the Transaction it mirrors. `GET /draft-transactions` rows
  gain `origin`, `purpose`, `bundle_key`, `entered_by` and
  `own_wallet_field`; Transactions gain `mirror_role` and `mirror_state`.
  The Android app does not hide Discard on a mirrored Draft yet: the
  server refuses it.

## [v1.14.0] — 2026-12-03

### Added

- **The ledger filters by Transaction type and by Uncategorized** (#136):
  the Filters panel on the Transactions tab has a Type filter — All types,
  Expense, Income, Transfer, Opening Balance — and the Category filter has
  an Uncategorized ("Senza categoria") entry next to All categories: the
  Expenses and Incomes with no Category, whether none was chosen or it was
  deleted, never a Transfer or an Opening Balance. Each shows a chip on
  the filtered line with its own ✕, and both "clear all" actions clear
  them. The two never contradict each other: a chosen Type greys out the
  Categories of the other type, Transfer and Opening Balance disable the
  Category filter and reset it, a chosen Category greys out every Type but
  its own, and Uncategorized leaves Expense and Income. A Ledger jump from
  the Wallets, Categories or Recurring screen resets the Type with the
  other filters. The Export honours both (Opening Balances are never
  exported, so that Type exports no rows). Served by the new `type` and
  `uncategorized` parameters of `GET /transactions` and
  `GET /transactions/export`. Web only for now.
- **The rows under the dashboard's category pie are a Ledger jump** (#137):
  tapping a row — on the Expenses or the Incomes side — opens the
  Transactions tab filtered to that row's Category and to the month the
  pie is showing, from its first day to its last, so the listed
  Transactions are the ones behind the row's figure. The Uncategorized row
  jumps to that month's Uncategorized Expenses or Incomes, whichever side
  was showing. The month arrives as the ordinary From/To filter and its
  "from – to" chip, next to the Category chip (and the Type chip for
  Uncategorized), each with its own ✕. Like every Ledger jump it replaces
  the previous filters, Type and search and closes the Filters panel. The
  month is copied once: the pie's month and the ledger's dates change
  independently afterwards, and a jump from the Categories screen still
  carries no dates. The rows are buttons, reachable and activatable by
  keyboard; the slices are not tappable. The Uncategorized row now reads
  "Senza categoria" in Italian, the same word as the ledger's filter. Web
  only; no backend change.

## [v1.13.0] — 2026-12-02

### Added

- **The dashboard's trend card has a Savings view** (#135): the toggle is
  now Expenses | Incomes | Savings ("Risparmi"). Savings shows each
  month's Monthly Savings — the Monthly Spendable minus that month's
  Discretionary Expenses, the Remaining Monthly Spendable as it stood on
  the month's last day — as one bar per month over the card's From/To
  range: green above a zero line for a month that stayed under its Budget,
  red below it for a month that exceeded it, the zero line sitting where
  the data puts it. Tapping a bar shows the signed amount ("+€150.00",
  "-€100.00"). It is a Budget figure, not cash: a one-off Income never
  raises it and a Recurring Cost due in the month counts whether paid or
  not; like the Budget it is derived on every read, so past months move
  when their definitions or Transactions change. The running month shows
  the figure so far and a future month the Budget it will have. Served by
  the new `GET /dashboard/savings-trend`. Web only for now.

## [v1.12.0] — 2026-12-02

### Changed

- **The Recurring screen is grouped into one section per Due Month**
  (#134): on both the Costs and the Incomes side, the active definitions
  sit under a month header ("December 2026" / "Dicembre 2026") styled like
  the Wallets and Categories sections. A definition's Due Month is the
  month of its oldest Unpaid, un-Skipped Occurrence — past, current or
  future — so one that is months late appears once, under its oldest
  unpaid month, with its "N unpaid" badge, and one paid ahead sits under
  the first month still owed. Sections run oldest first; rows inside by
  that date, then by name. The card now shows that same date, as
  "due {date}" instead of "next due {date}", so header and card always
  agree. The Frozen Recurring block is unchanged.

## [v1.11.0] — 2026-11-19

### Added

- **The Assistant listens on open and sends each Dictation** (ADR-0035,
  #133): tapping the Assistant button now starts a Dictation at once, with
  no microphone tap. A rising tone marks when the microphone is really
  listening and a falling one its end (synthesised in the browser, no audio
  file). When the user falls silent, or taps the microphone, what was heard
  is sent as the next turn after anything typed — reversing #132's "fills
  the box, never sends". Typing or pressing Send while it listens cancels it, closing drops
  it, a Dictation that heard nothing sends nothing, and the microphone is
  disabled while a reply is pending. A refused or blocked microphone shows
  no error and makes no sound; "Dictation did not work" is kept for failures
  the user did not choose.

- **OpenAI-compatible adapter for OpenRouter and Google Gemini** (ADR-0035,
  #131): an Account whose Assistant Settings name OpenRouter or Gemini now
  gets real turns through one chat-completions adapter
  (`app/assistant_openai_compatible.py`), parameterized by the base URL of
  the fixed provider table — never a user-entered URL. It translates the
  seam's shape both ways (the system prompt as the system message, one
  `tool` message per tool result keyed by call id, tool calls as
  `tool_calls` with JSON-encoded arguments, the four Draft tools as
  `function` tools with their schemas as-is, `tool_choice` passed through;
  back, `tool_calls` become tool-call blocks and `content` a text block,
  stopping with tool use, max tokens on `length`, else end of turn). An
  arguments string the model garbled is answered with a tool error that
  quotes it, never a 500; provider statuses map to the typed seam errors
  (401/403 and Gemini's 400 "API key" as a rejected key; 429/503 as busy
  with the delay from `Retry-After` or the body's `retryDelay`; the
  adapter's own timeout, set to the turn budget, as the timeout; anything
  else a 502 naming the provider's message with the key redacted). The key
  travels as a bearer token and is never logged; OpenRouter gets the app's
  attribution headers. No test touches the network: the translation and
  the status mapping run against recorded shapes through an httpx mock
  transport.
- **Anthropic adapter for the Assistant** (ADR-0035, #130): an Account whose
  Assistant Settings name Anthropic now gets real turns. The adapter
  (`backend/app/assistant_anthropic.py`, on the official `anthropic` SDK)
  implements the provider seam: the system prompt as the `system` field,
  the four Draft tools with `strict: true`, `tool_choice` auto (none once
  the step cap asks for the written answer), effort low, the model from
  the Assistant Settings and `max_tokens` 4096; the seam's transcript goes
  out as text, `tool_use` and `tool_result` blocks and the reply's text and
  tool calls come back as the seam's blocks (the model's thinking blocks
  are dropped, since the prompt is rebuilt each turn). Provider failures
  become the seam's typed errors — 401 the rejected key, 429/503 (and
  Anthropic's 529) busy with the delay from `retry-after-ms`, `Retry-After`
  or the body, the
  SDK timeout (set to the turn budget, no SDK retries: the loop owns the
  one retry) the gave-up reply — and anything else a 502 naming the status
  and the provider's message. The Assistant Key reaches the SDK client
  only and is scrubbed from every error message. Tests record the request
  and response shapes through a mock HTTP transport under the real SDK,
  so no test touches the network; the real-key walkthrough on the
  reference model is a manual check.
- **Assistant on every tab** (ADR-0035, #132): an Assistant button in the
  header of every tab, shown only while the Assistant Settings status
  reports configured — it goes the moment the key is removed in Settings,
  and a 409 from a turn (settings removed elsewhere) hides it too. It
  opens a centered modal (ADR-0008) with the conversation, a text box,
  Send and, where the browser has speech recognition, a microphone that
  dictates into the text box in the Account's Locale (`it-IT` / `en-US`)
  and never sends on its own. Send posts the transcript plus the sentence
  to `POST /assistant/turns`, shows the written reply, and carries the
  returned tail back untouched on the next Send; the turn bumps the cache
  clock (ADR-0022), so the Transactions tab shows the new Drafts in the
  background. The conversation lives in the modal only and is gone on
  close or reload. The server's replies for its bounds and the provider's
  failures read as ordinary Assistant lines; the hourly 429 and a provider
  failure get a line of the client's own.
- **Assistant bounds and provider failures** (ADR-0035, #129): a turn now
  stays within three per-Account bounds — 30 turns per hour (the next one
  answers 429 with `Retry-After` and a message in the Locale), 8 tool
  steps per turn (then the model is asked for its written answer with no
  further tools) and 30 s per turn (then the reply says the Assistant gave
  up on this turn) — each a setting (`BUDJETAME_ASSISTANT_TURNS_PER_HOUR`,
  `BUDJETAME_ASSISTANT_MAX_TOOL_STEPS`, `BUDJETAME_ASSISTANT_TURN_SECONDS`)
  and overridable through the app factory for tests. The hourly window is
  in memory, per process: enough for this single-instance app, and a
  restart only forgets it. Provider failures become one honest reply of a
  200 turn instead of a retry storm: a rejected key (401) points at
  Assistant Settings and is never retried; a busy provider (429 or 503) is
  waited out for the delay it announced (`Retry-After` or Gemini's
  `retryDelay`, or `BUDJETAME_ASSISTANT_RETRY_DEFAULT_SECONDS`, 5 s, when
  it announced none) and retried once while that fits the remaining turn
  budget, otherwise the reply says the provider is busy and names the
  seconds to wait; a model that never calls a tool — none in the
  conversation so far, none this turn — gets the reply that no Draft was
  written and that, if a money movement was named, this model cannot
  drive the Assistant; its own text is never shown, so a made-up "done"
  cannot pass for a Draft. All replies exist in English and Italian. The
  seam gains the typed errors the adapters raise (`AssistantKeyRejected`,
  `AssistantProviderBusy(retry_after_seconds=…)`, `AssistantProviderTimeout`
  for an adapter's own request timeout, which it sets to the turn budget),
  the helpers that read the announced delay, a `Clock` the turn budget is
  measured on, and a scripted fake that raises errors and spends time on a
  fake clock, so every bound is tested through HTTP without sleeping.
- **Assistant turn** (ADR-0035, #128): `POST /assistant/turns` runs the
  Assistant on the server, stateless: the client sends the transcript as
  it last received it plus the new sentence and gets back the written
  reply and the transcript tail. The system prompt is rebuilt each turn
  with today's date (Europe/Rome), the Locale and the Account's active
  Wallets, Categories and active Recurring definitions — never a ledger
  row, a balance or the Budget — and the model drives four tools bound to
  the Account: list, create, update and discard Draft Transactions. Update
  and discard accept only the Drafts the submitted transcript created; the
  tools clean a lax model's input (string ids, `"None"`, `1,20`) and refuse
  contradictions with a message naming the field to leave null. The model
  call is one seam (`app/assistant_seam.py`) with a scripted fake for
  tests; the Anthropic and OpenAI-compatible adapters are the next
  tickets, so the endpoint answers 501 for a configured provider until they
  land, and 409 without Assistant Settings.
- **Assistant Settings** (ADR-0035, #126): Settings gains an Assistant
  block where an Account picks a provider (Anthropic, OpenRouter, Google
  Gemini), pastes its Assistant Key and optionally types a model id; Save
  stores the three together, Remove clears them, and a status line reads
  "Configured: provider / model, key ends in …". The key is encrypted at
  rest (AES-GCM under the new `BUDJETAME_ASSISTANT_KEY_SECRET`, generated
  by the provision script next to the JWT secret) and is write-only: it
  appears in no response, Backup, Export or log, and a Restore never
  writes one. Switching provider replaces the key and resets the model to
  that provider's default. A key stored under a lost or rotated secret
  reads as "Not configured" and is re-entered.
- **API:** `GET`/`PUT`/`DELETE /assistant/settings` (status, set-or-replace,
  remove). `BUDJETAME_ASSISTANT_KEY_SECRET` is required by the compose
  files like the JWT secret.
- **Draft Transactions** (ADR-0036, #122, #123): a stored, Account-scoped
  record of a money movement the Assistant understood — the fields of a
  Transaction, any of which may still be missing — that counts for
  nothing: no Balance, Net Worth, Budget or dashboard figure includes it,
  no Export or Backup carries it, a Restore neither writes nor removes one,
  and the import Duplicate check ignores it. A Wallet deleted, a Category
  merged away or a Restore leaves a Draft that named them in place with
  that field missing. The Transactions tab pins the Drafts above the
  ledger, one row per Draft with the same columns as a Transaction row and
  each missing field marked, with Discard (no Undo). Approve and Edit come
  with #125; the Assistant that writes Drafts with #128.
- **API:** `GET`/`POST /draft-transactions`, `PATCH`/`DELETE
  /draft-transactions/{id}`; a foreign or missing Draft answers 403.
- **Assistant model picker fed by the provider's catalogue** (ADR-0035,
  #127): the Assistant block in Settings gains a "Pick a model" list for
  the chosen provider — Anthropic's three current models, OpenRouter's
  public catalogue kept to the models that can call tools with the free
  ones marked "— free", and the models a Google Gemini key can list (for
  Gemini the list fills as soon as the key field is left, before Save).
  Picking fills the model id; a typed id still overrides the picked one.
  When the list cannot load the block says why (key needed, key rejected
  by the provider, catalogue unreachable) and the typed id keeps working.
- **API:** `GET /assistant/models?provider=` lists the models of the
  Account's configured provider or of the one named; a key not yet saved
  travels in the `X-Assistant-Key` header. 409 without a key where one is
  needed, 422 when the provider rejects the key, 502 when its catalogue is
  unreachable — never a 500.
- **Approve and Edit a Draft Transaction** (ADR-0036, #122, #125): Approve
  on a Draft row is one tap that turns it into a Transaction through the
  same rules the form applies and removes the Draft in the same request —
  the Wallet's Balance moves only then, and the ledger shows the new row
  with the usual negative-Cash warning. A Draft the rules reject (a
  missing or frozen Wallet, a Category of the wrong type, a link on a
  frozen Recurring definition, a missing type, amount or date) opens
  pre-filled in the Transaction form instead, the rule message in its
  banner and the Field Errors on what is left; that form's Save completes
  the approval with the edited fields. Edit opens the same pre-filled form
  directly. A Draft is never approved twice.
- **API:** `POST /draft-transactions/{id}/approve`, taking an optional
  full `TransactionCreate` override; rule errors answer 422 with the
  message as `detail`, a Draft already approved or discarded answers 403.

## [v1.10.0] — 2026-11-17

### Added

- **A frozen Wallet or frozen Recurring definition with no history can be
  deleted for good, with Undo** (ADR-0034, #121). The read-only modal of a
  frozen thing gains a red Delete button below Unfreeze. One tap deletes;
  a 10-second Undo toast brings the very same Wallet or definition back,
  same id, still frozen. A Wallet any Transaction has ever touched (its
  own, a Transfer leg, an Opening Balance) and a definition with any
  linked Transaction are refused with a message that says why ("This
  wallet has 12 transactions", "3 transactions are linked to this
  recurring cost — unlink them first"): nothing is severed, no Balance or
  past Budget ever changes. Freeze stays the only action on an active row.
- The Undo toasts now live in the app shell: one stack for deleted
  Transactions, Wallets and Recurring definitions, visible on every tab,
  each toast naming what was deleted, at most three at a time. A Restore
  clears the stack.

### Changed

- **API:** Wallet freeze moved from `DELETE /wallets/{id}` to
  `POST /wallets/{id}/freeze` (returning the frozen Wallet, like the
  Recurring freeze); `DELETE /wallets/{id}` and `DELETE /recurring-costs/{id}`
  / `DELETE /recurring-incomes/{id}` now delete, and each resource gains a
  `POST …/undo` that re-inserts the deleted row. Recurring definitions
  expose their `freeze_date`.

## [v1.9.2] — 2026-11-11

### Fixed

- **A frozen Recurring definition no longer counts toward the Budget from
  its freeze date** (ADR-0028). Freezing a Recurring Cost or Recurring
  Income whose Occurrence was still due later in the month kept draining
  (or filling) Monthly Spendable; the Budget now stops at the freeze date,
  while the months before it keep their Occurrences exactly as they were.

### Changed

- **Recurring Costs and Recurring Incomes now share one implementation per
  tier** (ADR-0033, #120). The two resources, their URLs, bodies, error
  messages, screen sides and translations are unchanged; behind them the
  lifecycle (create, edit, freeze, unfreeze), the HTTP handlers, the wire
  shapes, and the web form, screen and modal exist once, with the kind as
  a value. The API docs name the shared wire shapes `RecurringDefinition…`
  instead of one family per kind, and the path parameter `definition_id`;
  the URLs themselves are the same.
- Every derived read about Occurrences — the Budget's due dates, the
  Backlog badge, the next due date, the Occurrence a new link pays, the
  Occurrences section and its skip/un-skip, the undo pin check — now comes
  from one **Occurrence Timeline** per definition (CONTEXT.md), loaded in
  two queries instead of five per Recurring definition on the list. The
  Timeline serves Recurring Costs and Recurring Incomes alike — the shared
  extraction ADR-0011 foresaw (addendum recorded there).
- The Occurrences section of a frozen definition lists nothing, and a skip
  on it is rejected: the freeze removed its Unpaid and Skipped Occurrences
  and generates no new ones (ADR-0028).
- Release candidates now deploy to dev: the stage VM was retired, and a
  `v*` tag deploys the exact release artifact to `dev.budjetame.de` for
  verification before the manual prod promote (ADR-0023 addendum).

## [v1.9.1] — 2026-11-09

### Fixed

- Production database durability: added a persistent 50 GB block volume for
  PostgreSQL data (ADR-0024). The database now survives instance termination
  (Oracle Always Free reclaim or accidental) because data lives on a detached
  block volume, not the ephemeral boot volume. The provisioning wizard
  creates, attaches, formats, and mounts the volume automatically.
- Documented the production data-loss incident and the fix (ADR-0024).

## [v1.9.0] — 2026-09-25

### Added

- **Undo — single-tap delete with 10-second undo toast stack** (ADR-0031) —
  deleting a Transaction is now a single tap (the two-tap "Tap again to
  confirm" is gone); the deletion happens immediately, and a stack of up to
  three **Undo toasts** appears at the bottom of the screen, each with its
  own 10-second countdown. Tapping **Undo** re-creates the very same
  Transaction through a dedicated endpoint. If the linked Recurring
  Occurrence was already paid by another Transaction in the meantime, the
  undo fails with an explicit message instead of silently re-linking.
  The window is client-enforced (10s per toast, dies with the session).
- **Undo preserves the recurring pin** — an undone Transaction that was
  linked to a Recurring Cost or Recurring Income comes back with its
  original link and Occurrence pin intact (issue #116).
- **Backup — export all** — a new **Backup** section in Settings with an
  "Export all" button that downloads a complete multi-sheet .xlsx of the
  whole Account state: Transactions (including Opening Balances), Wallets,
  Categories, Recurring Costs and Incomes, and skips, keyed by entity names
  with original database ids carried alongside. The file is the user's
  offline safety net (issue #112).
- **Restore — atomic rollback** — also in the Backup section, a restore
  flow that atomically replaces the Account's current data with a Backup
  file's contents in one all-or-nothing step, guarded by a two-step
  confirmation that first offers a fresh Export of the current state.
  A Backup whose origin marker doesn't match the signed-in Account warns
  before proceeding (issue #115).
- **i18n: Account Locale with Italian number/date formatting** — a Locale
  stored on the Account (not just the browser), auto-detected from the
  browser locale on first load, and changeable in Settings. Under `it`,
  amounts display Italian notation (`1.000,42 €`) and dates localize
  (issue #114).
- **i18n: react-intl UI catalogs** — `react-intl` with two message catalogs
  (`en`, `it`) wrapping the whole app in an `IntlProvider` on the Account's
  Locale. Italian translations for all core screens: dashboard, wallets,
  transactions, categories, recurring, and settings (issue #117).
- **i18n: remaining screens + client-side error catalogue** — Italian
  translations for the import, backup/restore, and onboarding screens, plus
  a client-side error catalogue mapping known backend messages and frontend
  fallbacks to Locale keys. Unknown server strings fall back to English
  (issue #118).

### Fixed

- **Frontend Docker build** — removed unused `render` imports in
  `RecurringCostForm.test.tsx` and `UndoToastStack.test.tsx` that blocked
  the TypeScript compilation step (`tsc -b`).

## [v1.8.0] — 2026-09-23

### Added

- **Form validation — submit-and-validate with inline Field Errors** (ADR-0029) —
  all six entity forms (Transaction, Recurring Cost, Recurring Income, Category,
  Wallet, Import row editor) now keep Save always clickable except while work is
  actually in flight; clicking Save on an invalid form reveals a **Field Error**
  inline beneath every wrong field and submits nothing, so a user can discover
  what is wrong and fix every error in one pass. Errors persist while typing and
  refresh only on the next Save attempt. Server rejections (duplicate names,
  merge collisions) keep the existing form-level banner.
- **Amount Input tolerance** — a shared `parseAmount` parser accepts both `.` and
  `,` as decimal separators: `17.5`, `17,5`, `2,002.01`, `1.000.420,45`,
  `1.000` and `1.000,00` all parse to the right value. A lone separator with
  exactly three digits after it (like `1.000`) is read as a thousands grouping,
  never a three-decimal fraction.
- **Recurring definitions can be frozen instead of deleted** (ADR-0028) — a freeze
  preserves the definition and its history, renders it collapsed (web) or
  read-only (forms with fields as text, no Save button), and hides its
  Occurrences from the unpaid tally. An unfreeze restores the record fully.
  Deleting a definition with linked Transactions now blocks with an error; only
  a freeze is offered.
- **Dashboard** — the Budget card now breaks Monthly Spendable into its
  components (income − costs) with a daily accrual line on every month frame,
  and supports a **month selector** so any month's budget is browsable.

### Fixed

- **Location permission no longer requested on save** — the device-location
  permission prompt appeared when saving a new Transaction without a location;
  it now only triggers when the user taps "Use my location".
- **GPS prefill removed** — location is only added on explicit user action.
- **Transaction form** — switching an Expense on a Contact Wallet to Income no
  longer silently swaps the Wallet to the first spendable one; the selection
  stays and Save shows "Incomes can't be recorded on contact wallets." instead.

### Changed

- **Amount and Opening balance fields** changed from `type="number"` to
  `type="text" inputMode="decimal"` so the browser never silently rejects
  locale-typed separators (`17.5` in an Italian-locale browser).
- **Save button rule** — disabled only for in-flight flags (submitting, GPS
  locating, Places lookup), never for validation.

## [v1.7.0] — 2026-09-11

### Added

- **The Budget card shows what's left of the month** — the frame line now
  reads "€500.00 this month (€16.60 per day)" and under it there is
  "€333.40 left this month": the Remaining Monthly Spendable — the Monthly
  Spendable minus the Discretionary Expenses dated from the 1st through
  today — so "how much can I still spend before the month ends" is answered
  on the card, next to the day's bucket. It counts today's unspent bucket
  and every future day's accrual, and a future-dated Expense reduces it
  only once its date arrives, like Spendable Today. When the whole frame is
  spent the figure goes negative and the line replaces the bucket's
  "€433.40 over today's budget" note with "€100.00 over this month's
  budget" — the month's bottom line, the debt no future accrual repays
  (#100).

## [v1.6.0] — 2026-09-04

### Added

- **Transfers crossing a Contact Wallet can carry the matching-direction
  recurring link** — a recurring receipt from a tracked person (Chiara's
  300 €/month) is recorded by hand as a Transfer — Contact Wallets are
  never the Wallet of an Income — and could never mark its Occurrence
  Paid, so the red "N unpaid" badge grew forever with no workaround.
  Now a Transfer between exactly one own Wallet and one Contact Wallet
  may link the matching kind: from a Contact Wallet a Recurring Income,
  to a Contact Wallet a Recurring Cost (money-out to a tracked person
  mirrors a linked Expense). The usual link contract applies unchanged:
  pays the oldest Unpaid Occurrence at link time, pinned on the row and
  never reassigned; Skipped Occurrences are never payable; unlinking or
  deleting the Transfer frees the Occurrence; deleting the definition
  severs it. An edit that would leave a link on a pair that no longer
  qualifies is rejected — never silently severed — and unlinking always
  succeeds. The form offers the picker on a Transfer only while the
  chosen pair qualifies (ADR-0027).
## [v1.5.0] — 2026-09-04

### Added

- **Recurring cards open the ledger filtered to the definition** — tapping
  a Recurring Cost or Recurring Income card — its name, amount, next due,
  badge — jumps to the Transactions tab pre-filtered to that definition's
  linked Transactions, the Wallets/Categories row pattern; a trailing ✎
  button opens the edit modal instead. The card Skip/Un-skip button is gone
  (ADR-0026).
- **The edit modal gains an Occurrences section** — every non-Paid
  Occurrence, each with its own Skip/Un-skip, in any order: the next
  incoming one on top — skipping it greys it and surfaces the following
  one, so a whole month can be excused in advance by tapping the top row
  repeatedly in one sitting — then every excused row greyed in date order
  with Un-skip, then the past rows (today first) down to the oldest. Paid
  history stays in the ledger; skipping an occurrence never counts it as
  unpaid, and paying one still means un-skipping first (#98).

### Changed

- **The red "N unpaid" badge is the only Backlog signal** — the "Overdue"
  mark and the "X costs overdue · N unpaid occurrences" summary line are
  gone from the Recurring screens: one fact, one signal (ADR-0025). A card
  shows the red "{N} unpaid" badge exactly when its Backlog is non-empty —
  an Occurrence due today stays unpaid until its linked Transaction is
  recorded.
- **The filtered line never wraps** — active filter chips stay on one line
  and scroll sideways when they overflow, with a fade on each edge that
  hides chips; **Export moved into the Filters panel**, where it sits next
  to Clear all and always downloads the view the filters describe.

## [v1.4.2] — 2026-09-04


### Fixed

- **Tapping the coloured bar itself shows the value chip** — the column's
  tap target now paints above the bar, so a tap on the bar (or a
  zero-month stub) lands on it and floats the chip, exactly like a tap
  on the column around it; keyboard access and the no-focus-ring-on-tap
  rule are unchanged (#97).

## [v1.4.1] — 2026-09-03

### Fixed

- **No focus rectangle on trend-column taps** — tapping a column no longer
  focuses the hit-target rect, so the browser's focus ring never appears
  around the whole column and lingers; the tap still selects the bar
  (darkened + value chip), and Tab + Enter/Space keep the keyboard ring
  (#96).
- **The trend chart's own horizontal scroll never switches tabs** — a
  drag that starts on a wide (scrollable) chart now scrolls the columns
  instead of counting as a tab swipe; a short range with nothing to
  scroll still swipes tabs like anywhere else (#96).

## [v1.4.0] — 2026-09-03

### Changed

- **Trend chart fills the card, even with few bars** — the plot's content
  width is max(fixed geometry, the card's inner width): a short From/To
  range now spreads its bars evenly across the whole card (bar widths
  unchanged, the gaps grown symmetrically, gridlines spanning the whole
  plot), while a wide range keeps the fixed layout and scrolls (#95).
- **Tapped bars show a value chip** — tapping a column (the whole column
  is the target) darkens the bar and floats a small chip just above it
  with that month's exact amount alone ("€42.50"; zero months "€0.00" the
  same way), clamped inside the chart's edges; tapping the same column
  again hides it. The old "Month · €amount" readout line above the chart
  is gone (#95).

## [v1.3.0] — 2026-09-03

### Changed

- **Recurring definitions carry one date** — the optional Due day / Due
  date override is gone (ADR-0024): an Occurrence's due date is its own
  date, and the start date is the definition's only date. Left empty at
  creation it becomes the creation day; afterwards it can be changed, never
  unset — a definition can no longer silently snap back to its creation day.
  Existing definitions that used an override migrate with their schedule
  preserved: the start date is rewritten to the override's day, and paid and
  skipped occurrences stay paid and skipped.
- **Recurring forms speak plainly** — the interval row reads "Repeats every
  N months" (the unit turns singular when N is 1), the start date is
  explained as "The first occurrence. Leave empty to start today." when
  creating, and editing requires the date.

## [v1.2.0] — 2026-09-03

### Added

- **Ledger jump** — tapping a Wallet row or a Category row opens the
  Transactions tab with the ledger pre-filtered to that Wallet or Category
  (filter state replaced, search cleared). Wallet rows keep Edit and
  Unfreeze as trailing buttons; frozen-wallet taps land on the read-only
  ledger (#90, #93, #94).
- **Place names** — transaction cards with a Place now read
  `📍 <place name>` next to the pin instead of a bare pin; cards whose
  location has coordinates only keep the bare pin (#91).

### Changed

- **Transactions tab chrome** — the redundant "All transactions" heading
  is gone; the toolbar pairs the search box with a Filters toggle; active
  filters appear as chips under the toolbar, each removable with its own
  ✕, plus Clear all and Export; Import is a muted text link beside New
  transaction; the Filters panel footer gained Clear all filters (#92).
- **Toolbar polish** — the Filters toggle no longer counts active filters
  (the chips already say it), the search bar gap matches the other tabs,
  and Export is labeled "Export to Excel".

## [v1.1.1] — 2026-09-02

### Added

- **Privacy policy** — a static privacy policy page at `/privacy.html`, the
  URL the Android app's Play Store listing points to.

### Changed

- **Sessions** — the deploy's compose now passes
  `BUDJETAME_JWT_EXPIRE_MINUTES` through with a 129600 (90 days) default,
  so the Android app's users don't re-login daily; per environment it
  stays overridable (budjetame-android spec #13).

## [v1.1.0] — 2026-08-26

### Added

- Ledger filtering by recurring link: a Recurring select in the Filters bar
  (All transactions / Recurring costs / Recurring incomes) narrows the ledger
  to Expenses linked to a Recurring Cost or Incomes linked to a Recurring
  Income. It composes with the existing filters and rides the export — what
  you see is what downloads (#85, #86).

### Changed

- Deployments are now release-driven: a `v*` tag builds both platforms and
  deploys to stage (the hard gate); prod deploys only via a manual run of
  the **CD (prod)** workflow at a stage-verified tag (ADR-0023).

## [v1.0.0] — 2026-08-25

First release. The full v1 feature set, verified by 444 backend tests, the
frontend test suite, and a production build. Tagged on the commit standing
behind the live deployment at budjetame.de.

### Added

- **Wallets** — CRUD for Checking, Credit Card, Cash, and Contact Wallets;
  Opening Balance transactions; every balance derived from the Wallet's
  transaction history, never stored; Net Worth as the sum of all balances;
  wallet sections by type with signed balances; freeze and unfreeze with
  read-only enforcement on frozen wallets (ADR-0002).
- **Transactions** — Expense, Income, and Transfer transactions; Transfers
  with Contact Wallet IOUs (ADR-0017); per-wallet history with filters;
  search by description keyword; cursor pagination and infinite scroll on the
  Transactions tab; Transaction form as a modal with inline creation of
  Categories, Wallets, and Recurring definitions from the selects.
- **Dashboard** — summary with Net Worth and month income vs. expenses;
  expense and income pie chart with reference month/year filter; monthly
  trend chart with a user-picked month range; toggle between Expenses and
  Incomes.
- **Categories** — CRUD; grouped sections, search, and a bottom-sheet modal;
  rename collisions merge instead of failing; merge confirm flow;
  uncategorize-on-delete.
- **Recurring** — Recurring Cost and Recurring Income definitions with
  derived Occurrences; linked Expenses/Incomes; Backlog, Overdue, and summary
  lines; skip occurrences (ADR-0016); definitions carry no Wallet or
  Category — those are chosen per payment (ADR-0015).
- **Locations** — geographic location with map picker and GPS prefill; Place
  reference fields end-to-end on the Transaction form; Leaflet/OpenStreetMap
  by default with a Google Maps provider switch (Places search); session
  opt-out for location prompts.
- **Import & Export** — Excel/CSV import with preview, duplicate detection,
  per-row re-validation, inline entity creation, and transactional confirm;
  Excel export of the filtered ledger in the import template format.
- **Accounts & access** — email+password registration; Google sign-in with
  auto-provisioned Accounts; password reset by email with single-use tokens;
  self-service account deletion; JWT authentication; every query scoped by
  Account with 403s for foreign data (ADR-0020, ADR-0021).
- **Platform** — Oracle Cloud Always Free deployment (Docker stack,
  provisioning wizard, pure-Python OCI client); HTTPS via Caddy
  (ADR-0018, ADR-0019); GitHub Actions CI/CD building native platform images
  per environment (dev/stage/prod).

### Changed

- Multi-user auth superseded the original single-user design: the seeded
  administrator Account is now one ordinary Account among many (ADR-0003 →
  ADR-0020).
- Recurring definitions carry no Wallet or Category (ADR-0015) — the
  originally planned fixed Wallet/Category was dropped after grilling.
- Dashboard month handled as a value type; import creation rules live in the
  transaction module; single ownership/name-availability module (refactors
  after the first tracer-bullet pass).

### Fixed

- Balance preview excluded the edited transaction itself.
- Cash-warning contract narrowed to writes and deletes, never reads.
- Transaction form never offers frozen wallets.
- Mobile Maps app opens the tapped place, not a literal `place_id` search.
- Google ID-token verification used the wrong transport — TypeError → 500 on
  the sign-in button.
- Wizards wrote to the wrong `.env` — the library's CWD-relative default
  swallowed the override.
- De-flaked TransactionsScreen sentinel tests (IntersectionObserver flush
  timing).
- Tabs keep alive once visited and revalidate in the background (ADR-0022).

[v1.0.0]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.0.0
[v1.1.0]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.1.0
[v1.1.1]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.1.1
[v1.8.0]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.8.0
[v1.9.0]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.9.0
[v1.9.1]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.9.1
[v1.9.2]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.9.2
[v1.10.0]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.10.0
[v1.11.0]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.11.0
[v1.12.0]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.12.0
[v1.13.0]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.13.0
[v1.14.0]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.14.0
[v1.15.0]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.15.0
[v1.16.0]: https://github.com/amedeo-pasanisi/budjetame-ai/releases/tag/v1.16.0
