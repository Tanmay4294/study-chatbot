"""Exercise the Phase 1 workspace in the running Compose stack."""
from uuid import uuid4
from playwright.sync_api import expect, sync_playwright
import os
import urllib.error
import urllib.request
from pathlib import Path
demo=os.environ.get("DEMO_DIR")
video_options={"record_video_dir":demo} if demo else {}

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(args=["--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream"])
    page = browser.new_page(**video_options)
    email = f"{uuid4().hex}@example.org"
    password = "browser account password"
    page.goto("http://localhost:5173/library")
    expect(page).to_have_url("http://localhost:5173/login")
    glass = page.locator("form").first.evaluate(
        "el => getComputedStyle(el).backdropFilter"
    )
    assert glass and glass != "none"
    page.emulate_media(reduced_motion="reduce")
    motion = page.locator("form").first.evaluate(
        "el => { const s = getComputedStyle(el); return [s.animationName, s.transitionDuration]; }"
    )
    assert motion[0] == "none" and motion[1] == "0s"
    page.emulate_media(reduced_motion="no-preference")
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
    old_session = next(
        cookie["value"] for cookie in page.context.cookies() if cookie["name"] == "session"
    )
    page.get_by_role("button", name="Sign out").click()
    expect(page.get_by_label("Email", exact=True)).to_be_visible()
    probe = urllib.request.Request(
        "http://localhost:5173/api/auth/me",
        headers={"Cookie": "session=" + old_session},
    )
    try:
        urllib.request.urlopen(probe)
        raise AssertionError("Old session cookie still works after logout")
    except urllib.error.HTTPError as error:
        assert error.code == 401
    page.get_by_label("Email", exact=True).fill(email)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("heading", name="Your dashboard")).to_be_visible()
    page.get_by_role("link", name="Library", exact=True).click()
    page.locator('input[type="file"]').set_input_files({
        "name": "Lecture.pdf", "mimeType": "application/pdf", "buffer": (Path(__file__).parent/"fixtures"/"Lecture.pdf").read_bytes()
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
    page.evaluate("""() => {window.originalMic=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices); navigator.mediaDevices.getUserMedia=async()=>{throw new DOMException('Denied','NotAllowedError')};}""")
    page.get_by_role("button",name="Ask by voice").click()
    expect(page.get_by_text("Microphone unavailable. You can still type your question.")).to_be_visible()
    page.get_by_label("Ask a question").fill("What instrument measures rainfall at the observatory?")
    page.get_by_role("button", name="Send", exact=True).click()
    page.get_by_role("button", name="Lecture [1]", exact=True).click()
    expect(page.locator("#source-preview blockquote")).to_contain_text("tipping bucket gauge")
    page.get_by_label("Answer format").select_option("notes")
    page.get_by_label("Ask a question").fill("What instrument measures rainfall at the observatory?")
    page.get_by_role("button", name="Send", exact=True).click()
    notes = page.locator(".notes-doc").last
    expect(notes).to_be_visible()
    expect(notes).to_contain_text("Key Points")
    expect(notes).to_contain_text("tipping bucket gauge")
    notes.locator(".chip").first.click()
    expect(page.locator("#source-preview blockquote")).to_contain_text("tipping bucket gauge")
    page.get_by_label("Answer format").select_option("plain")
    page.evaluate("() => {navigator.mediaDevices.getUserMedia=window.originalMic}")
    page.get_by_role("button",name="Ask by voice").click()
    page.wait_for_timeout(700)
    page.get_by_role("button",name="Stop recording").click()
    expect(page.get_by_label("Ask a question")).to_have_value("What about the lecture?")
    expect(page.get_by_role("button",name="Lecture [1]",exact=True)).to_have_count(1)
    page.get_by_label("Ask a question").fill("Which gauge does it use?")
    page.get_by_role("button",name="Send",exact=True).click()
    expect(page.get_by_role("button",name="Lecture [1]",exact=True)).to_have_count(2)
    page.get_by_role("button",name="Read aloud").last.click()
    expect(page.locator("audio")).to_be_visible(timeout=60000)
    page.get_by_role("button",name="Diagram this").last.click()
    expect(page.get_by_role("img",name="Diagram of this answer")).to_be_visible()
    expect(page.locator("figure figcaption")).to_contain_text("contains")
    page.get_by_role('button', name='Bookmark passage').click()
    expect(page.get_by_text('Passage bookmarked',exact=True)).to_be_visible()
    page.get_by_role("button", name="Semantic search").click()
    page.get_by_label("Search passages").fill("lecture")
    page.get_by_role("button", name="Search", exact=True).click()
    expect(page.get_by_role("status")).to_contain_text("1 passages")
    page.get_by_role("button", name="Conversation", exact=True).click()
    page.get_by_role("button", name="Finish session").click()
    page.get_by_role("link", name="Revision", exact=True).click()
    pack = page.locator('article').filter(has_text='rainfall').first
    expect(pack).to_contain_text('ready', timeout=90000)
    with page.expect_download() as downloaded:
        pack.get_by_role('link', name='Download HTML').click()
    from pathlib import Path
    import tempfile
    path = Path(tempfile.gettempdir()) / 'study-revision-offline.html'
    downloaded.value.save_as(path)
    offline = browser.new_context(offline=True,**video_options)
    offline_page = offline.new_page()
    requests = []
    offline_page.on('request', lambda request: requests.append(request.url))
    offline_page.goto(path.as_uri())
    offline_page.locator('details summary').first.click()
    expect(offline_page.locator('details').first).to_have_attribute('open', '')
    offline_page.get_by_label('Search this pack').fill('absent-search-phrase')
    expect(offline_page.locator('[data-search]').first).to_be_hidden()
    assert not [url for url in requests if url.startswith(('http:', 'https:'))]
    if demo: offline_page.wait_for_timeout(1500)
    offline.close()
    if demo: offline_page.video.path().rename(Path(demo)/"offline-revision-pack.webm")
    page.get_by_role("link",name="Audio",exact=True).click()
    for kind,label in [("podcast","Paper"),("summary","Revision pack")]:
        page.get_by_label("Audio format").select_option(kind)
        page.get_by_label(label,exact=True).select_option(index=1)
        with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/voice/jobs")) as generated:
            page.get_by_role("button",name="Generate audio").click()
        job_id=generated.value.json()["id"]
        recording = page.locator(f'audio[src="/api/voice/jobs/{job_id}/audio.wav"]')
        expect(page.get_by_role("link",name="Download WAV")).to_be_visible(timeout=60000)
        expect(recording).to_be_visible(timeout=60000)
        recording.evaluate("async el=>{await el.play(); el.pause();}")
        expect(page.locator(".audio-lines [aria-current=true]")).to_have_count(1)
        with page.expect_download() as audio_download:
            page.get_by_role("link",name="Download WAV").click()
        assert Path(audio_download.value.path()).read_bytes()[:4]==b"RIFF"
        page.get_by_role("button",name="Source 1",exact=True).first.click()
        expect(page.locator("blockquote")).to_contain_text("tipping bucket gauge")
        if kind=="podcast":
            expect(page.get_by_text("host",exact=True).first).to_be_visible()
            expect(page.get_by_text("analyst",exact=True).first).to_be_visible()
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
    page.get_by_role('link', name='Library', exact=True).click()
    import base64
    encoded=page.evaluate('''() => {const c=document.createElement('canvas');c.width=600;c.height=150;
      const x=c.getContext('2d');x.fillStyle='white';x.fillRect(0,0,c.width,c.height);
      x.fillStyle='black';x.font='italic 75px Arial';x.fillText('watre',30,100);return c.toDataURL('image/png').split(',')[1]}''')
    page.locator('input[type="file"]').set_input_files({'name':'Scan.png','mimeType':'image/png','buffer':base64.b64decode(encoded)})
    scan=page.get_by_role('row').filter(has_text='Scan')
    expect(scan).to_contain_text('needs_review',timeout=90000)
    scan.get_by_role('button',name='Review OCR').click()
    review=page.locator('section').filter(has=page.get_by_role('heading',name='Review recognized text'))
    expect(review.get_by_role('heading',name='Page 1')).to_be_visible()
    words=review.locator('input')
    if words.count():
        words.first.fill('water')
    else:
        review.locator('textarea').fill('water')
        review.get_by_role('button',name='Save transcription').click()
    review.get_by_role('button',name='Confirm and index').click()
    expect(scan).to_contain_text('ready',timeout=90000)
    page.get_by_role('link',name='Chat',exact=True).click()
    page.get_by_label('Scan',exact=True).check()
    page.get_by_role('button',name='Semantic search').click()
    page.get_by_label('Retrieval mode').select_option('keyword')
    page.get_by_label('Search passages').fill('water')
    page.get_by_role('button',name='Search',exact=True).click()
    expect(page.get_by_role('status')).to_contain_text('1 passages')
    setup=page.evaluate('''async () => {
      const token=document.cookie.split('; ').find(x=>x.startsWith('csrf=')).slice(5);
      const headers={'Content-Type':'application/json','X-CSRF-Token':token};
      const request=async(path,method,body)=>{const r=await fetch('/api'+path,{method,headers,body:JSON.stringify(body)});if(!r.ok)throw Error(await r.text());return r.status===204?null:r.json()};
      const docs=await (await fetch('/api/documents?status=ready')).json();
      const ids=docs.filter(d=>['Lecture','Second'].includes(d.title)).map(d=>d.id);
      const collection=await request('/collections','POST',{name:'Browser graph'});
      await request('/collections/'+collection.id+'/documents','PUT',{document_ids:ids});
      const pack=await request('/packs','POST',{collection_id:collection.id,settings:{}});
      return {collection:collection.id,pack:pack.id};
    }''')
    import time
    for _ in range(90):
        status=page.request.get('http://localhost:5173/api/packs/'+setup['pack']).json()['status']
        if status=='ready':break
        assert status!='failed'
        time.sleep(1)
    assert status=='ready'
    page.get_by_role('link',name='Research',exact=True).click()
    visual=page.locator('section.visual')
    visual.get_by_label('Graph collection').select_option(setup['collection'])
    visual.get_by_label('Lecture',exact=True).check()
    visual.get_by_label('Second',exact=True).check()
    visual.get_by_label('Include in revision pack').select_option(setup['pack'])
    visual.get_by_role('button',name='Generate diagram').click()
    expect(visual.get_by_role('status')).to_contain_text('Diagram generated',timeout=90000)
    expect(visual.locator('.react-flow__node').first).to_be_visible()
    page.wait_for_function('document.querySelectorAll(".visual .react-flow__edge").length>0')
    edge_count=visual.locator('.react-flow__edge').count()
    visual.locator('.react-flow__node').first.click()
    visual.get_by_role('button',name='Collapse connections').click()
    page.wait_for_function('(n)=>document.querySelectorAll(".visual .react-flow__edge").length<n',arg=edge_count)
    visual.get_by_role('button',name='Expand connections').click()
    expect(visual.locator('.react-flow__edge')).to_have_count(edge_count)
    edge=visual.locator('.react-flow__edge').first
    edge.click(force=True)
    expect(page.locator('#source-preview blockquote')).to_be_visible()
    with page.expect_download() as downloaded:
        page.evaluate('(id)=>{const a=document.createElement("a");a.href="/api/packs/"+id+"/download/html";a.click()}',setup['pack'])
    graph_path=Path(tempfile.gettempdir())/'study-graph-offline.html'
    downloaded.value.save_as(graph_path)
    graph_context=browser.new_context(offline=True)
    graph_page=graph_context.new_page();graph_requests=[]
    graph_page.on('request',lambda request:graph_requests.append(request.url))
    graph_page.goto(graph_path.as_uri())
    graph_image=graph_page.locator('img[src^="data:image/svg+xml;base64,"]')
    expect(graph_image).to_be_visible()
    assert graph_image.evaluate('(img)=>img.complete && img.naturalWidth>0')
    assert not [url for url in graph_requests if url.startswith(('http:','https:'))]
    graph_context.close()
    page.get_by_role("link",name="Studio",exact=True).click()
    page.get_by_label("Source document").select_option(label="Lecture")
    with tempfile.TemporaryDirectory() as directory:
        for style in ("glass","neo-brutal","minimal","neon","notebook"):
            page.get_by_label("Website style").select_option(style)
            with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/sites")) as created:
                page.get_by_role("button",name="Build website").click()
            assert created.value.status==201
            job=created.value.json()["id"]
            preview=page.locator('iframe[title="Study website"]')
            expect(preview).to_have_attribute("src","/api/sites/"+job+"/html")
            expect(preview).to_have_attribute("sandbox","allow-scripts")
            frame=preview.content_frame
            expect(frame.get_by_role("heading",name="Study notes")).to_be_visible()
            blocked=frame.locator("body").evaluate("""() => {try {void document.cookie; return false} catch(e) {return e.name === 'SecurityError'}}""")
            assert blocked
            with page.expect_download() as file:
                page.get_by_role("link",name="Download study website").click()
            path=Path(directory)/(style+".html")
            file.value.save_as(path)
            offline=browser.new_context(offline=True)
            tab=offline.new_page()
            network=[]
            tab.on("request",lambda r:network.append(r.url))
            tab.goto(path.as_uri())
            expect(tab.locator("section")).to_have_count(6)
            tab.locator("#cards summary").first.click()
            expect(tab.locator("#cards details").first).to_have_attribute("open","")
            assert not [url for url in network if url.startswith(("http:","https:"))]
            offline.close()
    page.context.close()
    if demo: page.video.path().rename(Path(demo)/"workspace-and-cited-comparison.webm")
    browser.close()


