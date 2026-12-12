"""Exercise the Phase 1 workspace in the running Compose stack."""
from uuid import uuid4
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page()
    email = f"{uuid4().hex}@example.org"
    password = "browser account password"
    page.goto("http://localhost:5173/library")
    expect(page).to_have_url("http://localhost:5173/login")
    page.get_by_role("link", name="Create an account").click()
    page.get_by_label("Email", exact=True).fill(email)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Create account").click()
    expect(page.get_by_role("heading", name="Your dashboard")).to_be_visible()
    for section in ("Library", "Chat", "Revision", "Practice", "Research"):
        page.get_by_role("link", name=section, exact=True).click()
        expect(page.get_by_role("heading", name=section, exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_role("heading", name="Sources")).to_be_visible()
    page.get_by_role("button", name="Sign out").click()
    page.get_by_label("Email", exact=True).fill(email)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("heading", name="Your dashboard")).to_be_visible()
    browser.close()
