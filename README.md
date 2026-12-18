<img src="custom_components/leicestershire_libraries/brand/icon.png" width="96" alt="Green fox reading a book">

# Leicestershire Libraries for Home Assistant

Unofficial, read-only integration for the Leicestershire library catalogue. Built with help from OpenAI Codex.

The integration signs in to the catalogue and scrapes loan details from the HTML of your account pages. It doesn’t use a library API, so changes to the website may interrupt updates.

## Setup

1. Add `https://github.com/sunnybacon/ha-leicestershire-libraries` to Marketplace as a custom integration repository. Enable prereleases, download and restart Home Assistant.
2. Add **Leicestershire Libraries** under **Settings → Devices & services**.
3. Select **Add library account** for each card. Enter a display name, card number and PIN. Reconfigure that account if the PIN changes.

## What you get

Each account and the household have loan, overdue and due-soon counts, next return date and last successful update. Loan sensors include book details. The household calendar groups returns by date.

Book details include a display name (`author`) and the original catalogue credit (`author_raw`).

Each book also reports whether it can be renewed now (`renewable`, true, false or null if unknown) and the catalogue message (`renewal_status`). Renew books through the catalogue.

Use `button.household_library_refresh` to refresh all cards. For one card, use `homeassistant.update_entity` on its loans sensor.

Polling defaults to hourly. Due soon includes today through seven days ahead. Change both under **Configure**. Incomplete household totals show as unavailable.

## Privacy

Home Assistant stores credentials in local configuration. Protect that directory and backups. Book details are visible in entity attributes and calendar events.
