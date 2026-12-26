<img src="custom_components/leicestershire_libraries/brand/icon.png" width="96" alt="Green fox reading a book">

# Leicestershire Libraries for Home Assistant

Unofficial Home Assistant integration for Leicestershire library loans and renewals. Built with help from OpenAI Codex.

[Changelog](CHANGELOG.md) · [Releases](https://github.com/sunnybacon/ha-leicestershire-libraries/releases)

The integration signs in to the catalogue and scrapes loan details from the HTML of your account pages. It doesn’t use a library API, so changes to the website may interrupt updates.

## Setup

1. Add `https://github.com/sunnybacon/ha-leicestershire-libraries` to Marketplace as a custom integration repository. Enable prereleases, download and restart Home Assistant.
2. Add **Leicestershire Libraries** under **Settings → Devices & services**.
3. Select **Add library account** for each card. Enter a display name, card number and PIN. Reconfigure that account if the PIN changes.

## What you get

Each account and the household have loan, overdue and due-soon counts, next return date and last successful update. Loan sensors include book details. The household calendar groups returns by date.

Book details include a display name (`author`) and the original catalogue credit (`author_raw`).

Each book includes `renewable`, `renewal_status`, `renewals_remaining` and `renewal_charge` (GBP). Unknown values are null. Use `renewal_decision` (`renewable`, `temporary`, `must_return` or `needs_checking`) and `renewal_reason` for reminders.

Use `button.household_library_refresh` to refresh all cards. For one card, use `homeassistant.update_entity` on its loans sensor.
The button exposes `refreshing` and `next_refresh_allowed` (UTC), so dashboards can show progress and wait for every eligible card’s 30-second cooldown.

Scheduled refreshes start at 06:00 UK time each day and pause from 22:00 to 05:59. Each slot has a random delay of up to 15 minutes. Choose 2 (default), 3, 4, 6, 8, 12 or 24 hours under **Configure**. Hourly settings upgrade to two hours. Startup, manual refreshes and renewals work at any time without shifting the schedule.

Due soon includes today through seven days ahead by default. Incomplete household totals show as unavailable.

Scheduled polls skip cards successfully checked in the last 15 minutes, including by a renewal action. Manual refreshes keep their 30-second cooldown.

Temporary failures retry at the next scheduled refresh. Sign-in failures pause polling for that card. **Download diagnostics** shows the last failure time, reason and consecutive failure count per anonymous account. Failure details survive recovery until the integration reloads or Home Assistant restarts.

## Renewals

Polling never renews books. Calling these actions submits **real renewals** for eligible, confirmed free loans within the due-soon window. Renewing early can cost borrowing time.

- `leicestershire_libraries.renew_book` takes the account display name (`account`), `record_id` and current `due_date` (YYYY-MM-DD).
- `leicestershire_libraries.renew_account` takes `account`. `leicestershire_libraries.renew_household` covers all cards.

Both bulk actions accept `days_remaining`. Set it to `1` for tomorrow only. Omit it for the whole window. Capture the response for per-book `results`, the `renewed` count and a `needs_checking` flag. Check uncertain results in the catalogue before trying again.

## Privacy

Home Assistant stores credentials in local configuration. Protect that directory and backups. Book details are visible in entity attributes and calendar events.
