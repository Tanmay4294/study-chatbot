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
    page.get_by_role('button', name='Bookmark passage').click()
    expect(page.get_by_role('status')).to_contain_text('Passage bookmarked')
    page.get_by_role("button", name="Semantic search").click()
    page.get_by_label("Search passages").fill("lecture")
    page.get_by_role("button", name="Search", exact=True).click()
    expect(page.get_by_role("status")).to_contain_text("1 passages")
    page.get_by_role("button", name="Conversation", exact=True).click()
    page.get_by_role("button", name="Finish session").click()
    page.get_by_role("link", name="Revision", exact=True).click()
    pack = page.locator('article').filter(has_text='lecture').first
    expect(pack).to_contain_text('ready', timeout=90000)
    with page.expect_download() as downloaded:
        pack.get_by_role('link', name='Download HTML').click()
    from pathlib import Path
    import tempfile
    path = Path(tempfile.gettempdir()) / 'study-revision-offline.html'
    downloaded.value.save_as(path)
    offline = browser.new_context(offline=True)
    offline_page = offline.new_page()
    requests = []
    offline_page.on('request', lambda request: requests.append(request.url))
    offline_page.goto(path.as_uri())
    offline_page.locator('details summary').first.click()
    expect(offline_page.locator('details').first).to_have_attribute('open', '')
    offline_page.get_by_label('Search this pack').fill('absent-search-phrase')
    expect(offline_page.locator('[data-search]').first).to_be_hidden()
    assert not [url for url in requests if url.startswith(('http:', 'https:'))]
    offline.close()
    page.get_by_role('link', name='Practice', exact=True).click()
    page.get_by_label('Revision pack').select_option(index=1)
    page.get_by_role('button', name='Generate questions').click()
    expect(page.get_by_role('status')).to_contain_text('distinct questions', timeout=90000)
    page.get_by_role('button', name='Start timed test').first.click()
    expect(page.get_by_role('timer')).to_be_visible()
    page.reload()
    page.get_by_role('button', name='Resume test').first.click()
    expect(page.get_by_role('timer')).to_be_visible()
    page.get_by_role('button', name='Submit test').click()
    expect(page.get_by_role('heading', name='Score 0 / 1')).to_be_visible()
    page.get_by_role('button', name='difficult', exact=True).first.click()
    expect(page.get_by_role('status')).to_contain_text('Next review')
    page.get_by_role('link', name='Library', exact=True).click()
    page.locator('input[type="file"]').set_input_files({
        'name':'Second.txt','mimeType':'text/plain','buffer':b'A different lecture offers another experimental result.'
    })
    expect(page.get_by_role('row').filter(has_text='Second')).to_contain_text('ready',timeout=90000)
    page.get_by_role('link', name='Research', exact=True).click()
    expect(page.get_by_role('heading', name='Document references and versions')).to_be_visible()
    page.get_by_label('Lecture',exact=True).check()
    page.get_by_label('Second',exact=True).check()
    page.get_by_role('button',name='Compare',exact=True).click()
    expect(page.get_by_role('status')).to_contain_text('Comparison ready',timeout=120000)
    citations=page.get_by_role('button',name='Open cited passage')
    citations.nth(0).click()
    expect(page.locator('#source-preview blockquote')).to_be_visible()
    citations.nth(1).click()
    expect(page.locator('#source-preview blockquote')).to_be_visible()
    page.get_by_label('Document', exact=True).select_option(index=1)
    expect(page.get_by_text('Needs review: authors, year')).to_be_visible()
    page.get_by_label('Note on selected document').fill('Review this passage')
    page.get_by_role('button', name='Save note').click()
    expect(page.locator('article').filter(has_text='Review this passage')).to_be_visible()
    browser.close()


