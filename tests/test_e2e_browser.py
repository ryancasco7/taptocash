"""Optional Playwright E2E browser journey tests.

Run after installing Chromium (`playwright install chromium`) and starting the server:
    TAPCASH_E2E_URL=http://127.0.0.1:5000 pytest tests/test_e2e_browser.py
"""

import os
import pytest

E2E_URL = os.getenv("TAPCASH_E2E_URL")


@pytest.mark.skipif(not E2E_URL, reason="Set TAPCASH_E2E_URL to run live Playwright browser tests.")
def test_landing_and_register_journey():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(E2E_URL)
        assert "TapCash" in page.title()
        page.click("text=Play Free")
        assert "/register" in page.url
        browser.close()
