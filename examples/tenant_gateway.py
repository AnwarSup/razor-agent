"""Tenant gateway API example."""

import os
import httpx

BASE_URL = os.environ.get("RAZOR_BASE_URL", "http://127.0.0.1:8787")
TENANT_KEY = os.environ.get("RAZOR_TENANT_KEY", "replace-me")


def main() -> None:
    with httpx.Client(base_url=BASE_URL, timeout=30.0) as client:
        resp = client.post(
            "/gateway/run",
            headers={"X-Razor-Key": TENANT_KEY},
            json={"user_input": "draft a launch checklist"},
        )
        resp.raise_for_status()
        print(resp.json())


if __name__ == "__main__":
    main()
