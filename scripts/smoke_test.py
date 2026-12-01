"""Smoke-test a running app the way a first-time visitor would (a fresh browser, no saved state).

    pip install playwright          # one-time; uses your installed Google Chrome
    python scripts/smoke_test.py https://<app>.streamlit.app

The password is read from the APP_PASSWORD environment variable, or from
.streamlit/secrets.toml if that isn't set. It's never printed. Only sample ads
are used, which come from cached results, so the test costs nothing.

Checks: the password gate; the home page; a submitter checking the brief's
demo ad (2 problems); the reviewer queue (seeded ads, some ready to approve);
opening an ad; the audit log. Screenshots go to ./smoke-test-screens/.
"""

from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

OUT = Path("smoke-test-screens")


def password() -> str:
    if os.environ.get("APP_PASSWORD"):
        return os.environ["APP_PASSWORD"]
    return tomllib.loads(Path(".streamlit/secrets.toml").read_text(encoding="utf-8"))["APP_PASSWORD"]


def step(page: Page, name: str, check) -> None:
    try:
        check()
        print(f"  ✓ {name}")
    except Exception as e:  # report every step, don't stop at the first
        print(f"  ✗ {name}: {str(e).splitlines()[0]}")
        step.failed = True
    page.screenshot(path=str(OUT / f"{len(list(OUT.iterdir())):02d}-{name.split(':')[0].replace(' ', '-')}.png"))


step.failed = False


def run(url: str) -> int:
    OUT.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 1000})  # fresh: like a private window
        page = context.new_page()
        page.set_default_timeout(90_000)  # a sleeping Community Cloud app takes a while to wake
        print(f"Smoke test: {url}")
        page.goto(url)
        app = page.frame_locator("iframe[title='streamlitApp']") if "streamlit.app" in url else page
        pw = app.locator("input[type=password]")
        step(page, "password gate shown", lambda: expect(pw).to_be_visible(timeout=180_000))
        pw.fill(password())
        app.get_by_role("button", name="Sign in").click()
        step(page, "home page after sign-in", lambda: expect(app.get_by_text("I'm submitting an ad")).to_be_visible())

        app.get_by_role("button", name="Start as a submitter").click()
        app.get_by_text("Try a sample").click()
        app.get_by_role("button", name="Check", exact=True).click()
        # The first check after a (re)deploy also builds the shared queue: allow for a cold start.
        step(page, "submitter: brief demo shows 2 problems",
             lambda: expect(app.get_by_text("2 problems to fix")).to_be_visible(timeout=240_000))

        app.get_by_role("link", name="Home").click()
        app.get_by_role("button", name="Start as a reviewer").click()
        step(page, "reviewer: queue lists seeded ads",
             lambda: expect(app.get_by_text("Needs a full review").first).to_be_visible())
        app.get_by_role("button", name="Open").first.click()
        step(page, "reviewer: an ad opens with a decision bar",
             lambda: expect(app.get_by_role("button", name="Request changes")).to_be_visible())

        app.get_by_role("link", name="Audit log").click()
        step(page, "audit log with a CSV download",
             lambda: expect(app.get_by_text("Download the full log (CSV)")).to_be_visible())
        browser.close()
    print("FAILED" if step.failed else "All checks passed", f"(screenshots in {OUT}/)")
    return 1 if step.failed else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(run(sys.argv[1]))
