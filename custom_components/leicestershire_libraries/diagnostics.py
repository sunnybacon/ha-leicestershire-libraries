"""Report cached refresh health without account or loan details."""

from .model import DEFAULT_HOURS


async def async_get_config_entry_diagnostics(hass, entry):
    """Never access the catalogue or include raw errors in diagnostics."""
    return {
        "refresh_interval_hours": entry.options.get("hours", DEFAULT_HOURS),
        "accounts": [
            {
                "available": account.ok,
                "sign_in_blocked": account.blocked,
                "last_attempt": account.attempt.isoformat() if account.attempt else None,
                "last_success": account.updated.isoformat() if account.updated else None,
                "last_failure": account.last_failure.isoformat() if account.last_failure else None,
                "last_failure_reason": account.last_failure_reason,
                "consecutive_failures": account.failures,
            }
            for account in entry.runtime_data.accounts.values()
        ],
    }
