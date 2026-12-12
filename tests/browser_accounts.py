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
    page.get_by_role("link", name="Library", exact=True).click()
    page.locator('input[type="file"]').set_input_files({
        "name": "Lecture.txt", "mimeType": "text/plain", "buffer": b"Evidence from a lecture."
    })
    row = page.get_by_role("row").filter(has_text="Lecture")
    expect(row).to_contain_text("ready", timeout=90000)
    row.get_by_role("button", name="Lecture").click()
    expect(page.get_by_title("Document preview")).to_be_visible()
    page.get_by_label("Search titles").fill("nothing-matches")
    expect(page.get_by_text("No documents match this view.")).to_be_visible()
    page.get_by_role("link", name="Chat", exact=True).click()
    page.get_by_label("Lecture", exact=True).check()
    page.get_by_label("Retrieval mode").select_option("keyword")
    page.get_by_label("Ask a question").fill("lecture")
    page.get_by_role("button", name="Send", exact=True).click()
    page.get_by_role("button", name="Lecture [1]", exact=True).click()
    expect(page.locator("#source-preview blockquote")).to_contain_text("Evidence from a lecture.")
    page.get_by_role("button", name="Semantic search").click()
    page.get_by_label("Search passages").fill("lecture")
    page.get_by_role("button", name="Search", exact=True).click()
    expect(page.get_by_role("status")).to_contain_text("1 passages")
    browser.close()


