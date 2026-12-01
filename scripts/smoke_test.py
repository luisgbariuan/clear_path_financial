"""Smoke-test a running app the way a first-time visitor would (a fresh browser, no saved state).

    pip install playwright          # one-time; uses your installed Google Chrome
    python scripts/smoke_test.py https://<app>.streamlit.app
    python scripts/smoke_test.py https://<app>.streamlit.app --submit

The password is read from the APP_PASSWORD environment variable, or from
.streamlit/secrets.toml if that isn't set. It's never printed. Two files from
demo-uploads/ are uploaded; their results are cached, so the test costs nothing.

Without --submit the test only looks: the password gate; the home page; a
submitter uploading two files and seeing one problem and one clean ad; the
reviewer's queue and the audit log opening. Nothing is sent to the queue.

With --submit it also submits the two ads, finds them routed in the queue,
opens one, and then presses "Start over", which empties the app FOR EVERYONE.
Use it right after a deploy, not while someone is using the app.
Screenshots go to ./smoke-test-screens/.
"""

from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

OUT = Path("smoke-test-screens")
PACK = Path(__file__).resolve().parent.parent / "demo-uploads"
FILES = ["04-card-brochure.pdf", "06-card-partner-slide.pptx"]  # nothing found; one problem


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


def run(url: str, submit: bool) -> int:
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
        step(page, "home page after sign-in", lambda: expect(app.get_by_text("How to use it")).to_be_visible())

        app.get_by_role("button", name="Start as a submitter").click()
        expect(app.get_by_text("1. Add your ads")).to_be_visible(timeout=240_000)
        app.locator("input[type=file]").set_input_files([str(PACK / name) for name in FILES])
        check = app.get_by_role("button", name="Check", exact=True)
        step(page, "submitter: two files attached", lambda: expect(check).to_be_enabled())
        check.click()
        # The first check after a (re)deploy loads the rules and the cache: allow for a cold start.
        step(page, "submitter: two uploads checked, one clean and one with a problem",
             lambda: expect(app.get_by_text("1 will arrive ready to approve and 1 will get a full review"))
             .to_be_visible(timeout=240_000))
        if submit:
            app.get_by_role("button", name="Submit all 2").click()
            step(page, "submitter: both ads submitted and routed",
                 lambda: expect(app.get_by_text("Submitted 2 ads: 1 ready to approve, 1 for a full review"))
                 .to_be_visible())

        app.get_by_role("link", name="Home").click()
        app.get_by_role("button", name="Start as a reviewer").click()
        step(page, "reviewer: the queue opens",
             lambda: expect(app.get_by_text("Needs a full review").first).to_be_visible())
        if submit:
            app.get_by_role("button", name="Open").first.click()
            step(page, "reviewer: an ad opens with a decision bar",
                 lambda: expect(app.get_by_role("button", name="Request changes")).to_be_visible())

        app.get_by_role("link", name="Audit log").click()
        step(page, "audit log with a CSV download",
             lambda: expect(app.get_by_text("Download the full log (CSV)")).to_be_visible())
        if submit:
            app.get_by_role("link", name="Home").click()
            app.get_by_role("button", name="Start over").click()  # opens the confirmation
            app.get_by_role("button", name="Start over").last.click()
            step(page, "start over leaves the app empty",
                 lambda: expect(app.get_by_text("Everything was cleared")).to_be_visible())
        browser.close()
    print("FAILED" if step.failed else "All checks passed", f"(screenshots in {OUT}/)")
    return 1 if step.failed else 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--submit"]
    if len(args) != 1:
        sys.exit(__doc__)
    sys.exit(run(args[0], submit="--submit" in sys.argv))
