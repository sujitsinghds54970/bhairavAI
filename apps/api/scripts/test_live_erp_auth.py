from __future__ import annotations

import os
from pathlib import Path

import httpx


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main() -> int:
    values: dict[str, str] = {}
    for env_path in (
        Path("/app/.env"),
        Path("/app/.env.production"),
        Path(".env"),
        Path(".env.production"),
    ):
        values.update(read_env_file(env_path))

    client_id = os.getenv("ERP_CLIENT_ID", values.get("ERP_CLIENT_ID", "")).strip()
    client_secret = os.getenv("ERP_CLIENT_SECRET", values.get("ERP_CLIENT_SECRET", "")).strip()
    base_url = os.getenv(
        "ERP_API_BASE_URL",
        values.get("ERP_API_BASE_URL", "https://vaidyavihar.com"),
    )
    token_path = os.getenv(
        "ERP_TOKEN_ENDPOINT",
        values.get(
            "ERP_TOKEN_ENDPOINT",
            values.get("ERP_OAUTH_TOKEN_PATH", "/api/v1/oauth/token"),
        ),
    )

    url = f"{base_url.rstrip('/')}/{token_path.lstrip('/')}"
    data = {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret,
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}

    print(f"ERP OAuth URL: {url}")
    print(f"Client ID configured: {bool(client_id)}")
    print(f"Client secret configured: {bool(client_secret)}")
    if not client_id or not client_secret:
        print("Missing ERP_CLIENT_ID or ERP_CLIENT_SECRET")
        return 1

    try:
        with httpx.Client(
            timeout=httpx.Timeout(15.0, connect=5.0),
            follow_redirects=False,
        ) as client:
            response = client.post(url, data=data, headers=headers)
    except httpx.HTTPError as exc:
        print(f"Request error: {type(exc).__name__}: {exc}")
        return 1

    print(f"HTTP status: {response.status_code}")
    print(f"Response body: {response.text}")
    return 0 if response.is_success else 1


if __name__ == "__main__":
    raise SystemExit(main())
