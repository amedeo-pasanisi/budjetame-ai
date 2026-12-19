# Verified email is the Account's identity key

A Google sign-in whose verified email matches an existing password Account enters that Account — the email is the single identity key, and password and Google are two doors into the same data. Keying identity on Google's `sub` instead would silently fork one person into two Accounts when they register with email and later click Google; blocking the Google sign-in protected the database but locked the user out of Google sign-in forever. Linking is safe because Google has already verified ownership of the email — the same proof a password reset relies on.

**Status**: accepted.

## Amendment (2026-12-19): an unproven email does not keep its password

"Linking is safe because Google has already verified ownership" held for the Google side only. Registration takes the email on trust (ADR-0020), so anyone could register someone else's address with a password of their own and wait: when the owner later signed in with Google they entered that Account, and the password — and every session opened with it — kept working for whoever registered it.

The Account now records whether its email was ever proven (`email_proven`): by a Google sign-in, or by setting a password from the link of a reset email. The first Google sign-in of an unproven Account hands it over to the owner: its password goes and its sessions end (`session_epoch`, carried by every session token), and so does everything that would go on telling the registrant what the owner does — its Contact links and open invitations (a link would mirror the owner's Transactions to the other side) and its Assistant Settings (a key of the registrant's would receive what the owner says). A password reset proves the email and ends the earlier sessions too. Once proven, password and Google are again two doors into the same data. Accounts that existed before the change and have a password count as unproven: nothing on record says otherwise, and the cost to their owner is one reset email.

Considered and rejected: confirming the email at registration (the app would need working outbound mail before anyone could register, and dev and self-hosted setups run without SMTP); deleting the unproven Account on the owner's arrival (it would also delete the data of an owner who registered with a password and only later clicked Google). What the squatter may have entered in the ledger stays in the Account for the owner to see and remove.
