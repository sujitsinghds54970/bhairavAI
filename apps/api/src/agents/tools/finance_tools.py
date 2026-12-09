import asyncio
import re
from typing import Any

import plaid
from plaid.api import plaid_api
from plaid.model.transactions_sync_request import TransactionsSyncRequest

from src.core.config import Settings, get_settings

_AMOUNT = re.compile(
    r"(?:₹|INR\b|Rs\.?\s*)\s*([0-9][0-9,]*(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
_VENDOR = re.compile(
    r"\b(?:at|to|from|merchant(?:\s+is)?)\s+([A-Za-z0-9&.' -]{2,80}?)(?=[,.;\n]|$)",
    re.IGNORECASE,
)


def parse_bank_email(email_body: str) -> dict[str, Any]:
    amount_match = _AMOUNT.search(email_body)
    vendor_match = _VENDOR.search(email_body)
    amount = float(amount_match.group(1).replace(",", "")) if amount_match else None
    vendor = vendor_match.group(1).strip(" .") if vendor_match else None
    transaction_type = (
        "debit"
        if re.search(r"\b(debit(?:ed)?|spent|withdrawn|purchase)\b", email_body, re.IGNORECASE)
        else "credit"
        if re.search(r"\b(credit(?:ed)?|received|deposit(?:ed)?)\b", email_body, re.IGNORECASE)
        else "unknown"
    )
    return {
        "amount": amount,
        "currency": "INR" if amount_match else None,
        "vendor": vendor,
        "type": transaction_type,
        "parsed": amount is not None or vendor is not None,
    }


def _plaid_host(environment: str) -> str:
    hosts = {
        "sandbox": plaid.Environment.Sandbox,
        "production": plaid.Environment.Production,
    }
    try:
        return hosts[environment]
    except KeyError as exc:
        raise ValueError("PLAID_ENV must be sandbox, development, or production.") from exc


def _plaid_client(settings: Settings) -> Any:
    if not settings.plaid_client_id or not settings.plaid_secret:
        raise RuntimeError("PLAID_CLIENT_ID and PLAID_SECRET are not configured.")
    configuration = plaid.Configuration(
        host=_plaid_host(settings.plaid_env),
        api_key={
            "clientId": settings.plaid_client_id,
            "secret": settings.plaid_secret,
        },
    )
    return plaid_api.PlaidApi(plaid.ApiClient(configuration))


async def sync_bank_transactions(
    cursor: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        return {
            "source": "mock",
            "added": [],
            "modified": [],
            "removed": [],
            "next_cursor": cursor,
            "has_more": False,
        }
    if not active_settings.plaid_access_token:
        raise RuntimeError(
            "PLAID_ACCESS_TOKEN is not configured. Link an account with Plaid Link first."
        )
    if active_settings.plaid_env != "sandbox" and not active_settings.allow_live_finance:
        raise RuntimeError(
            "Live Plaid sync is disabled. Set ALLOW_LIVE_FINANCE=true after review."
        )

    client = _plaid_client(active_settings)
    request = TransactionsSyncRequest(
        access_token=active_settings.plaid_access_token,
        count=500,
        **({"cursor": cursor} if cursor else {}),
    )
    response = await asyncio.to_thread(client.transactions_sync, request)
    payload = response.to_dict()
    return {
        "source": "live",
        "added": payload.get("added", []),
        "modified": payload.get("modified", []),
        "removed": payload.get("removed", []),
        "next_cursor": payload.get("next_cursor"),
        "has_more": bool(payload.get("has_more", False)),
    }
