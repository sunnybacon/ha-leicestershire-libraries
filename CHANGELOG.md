# Changes

## 0.3.6 — 2026-12-26

- Skip scheduled reads for cards successfully checked in the previous 15 minutes. Give on-the-hour renewals a five-second head start. Manual refreshes keep the 30-second cooldown.

## 0.3.5 — 2026-12-26

- Start scheduled refreshes at 06:00 UK time, skip 22:00–05:59 and add a random delay of up to 15 minutes per slot.
- Move hourly installations to the new two-hour minimum and default. Manual refreshes, startup and renewals are unchanged.

## 0.3.4 — 2026-12-26

- Skip scheduled refreshes from 03:00 to 05:59 UK time. Startup, manual refreshes and renewals are unaffected.

## 0.3.3 — 2026-12-22

- Show refresh progress and the next manual refresh time on the household button. Ignore repeat presses during a refresh.

## 0.3.2 — 2026-12-20

- Retry temporary failures at the next scheduled refresh. Keep the sign-in block and 30-second manual refresh cooldown.
- Add anonymous refresh diagnostics and retain the last failure time and reason after recovery.

## 0.3.1 — 2026-12-19

- Align scheduled refreshes to UK clock hours. Manual refreshes and renewal checks no longer shift the schedule.
- Offer eight polling intervals from 1 to 24 hours. Older unsupported intervals round up on upgrade.

## 0.3.0 — 2026-12-19

- Add actions to renew eligible free loans by book, account or household and verify the new due dates.
- Show remaining renewals, charges and reasons a book needs returning or checking.

## 0.2.0 — 2026-12-18

- Show renewal eligibility and the catalogue’s status message for each book.

## 0.1.0-beta.4 — 2026-12-18

- Format author names for display and keep the original catalogue credit in `author_raw`.

## 0.1.0-beta.3 — 2026-12-18

- Replace individual refresh buttons with one household refresh button.

## 0.1.0-beta.2 — 2026-12-18

- Add an original fox and book icon.

## 0.1.0-beta.1 — 2026-12-18

- Add multiple library cards, account and household loan sensors, and a returns calendar grouped by due date.
