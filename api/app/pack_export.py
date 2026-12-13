from jinja2 import Environment, BaseLoader, select_autoescape

TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ pack.title }}</title><style>
body{font:16px/1.55 system-ui,sans-serif;max-width:860px;margin:auto;padding:1rem}
nav a{margin-right:.8rem} details,blockquote{border:1px solid #cbd5e1;border-radius:8px;padding:.6rem;margin:.5rem 0}
section{white-space:pre-wrap} @media print{nav,#q{display:none}details{break-inside:avoid}details:not([open])>*{display:block}}
</style></head><body><h1>{{ pack.title }}</h1><label for="q">Search this pack</label>
<input id="q" type="search"><nav>{% for s in sections %}<a href="#s{{ s.id|default(loop.index) }}">{{ s.title }}</a>{% endfor %}</nav>
{% for s in sections %}<section id="s{{ s.id|default(loop.index) }}" data-search><h2>{{ s.title }}</h2><p>{{ s.body }}</p>
{% if s.kind == 'paths' %}<ol>{% for target in sections if target.kind == 'chapter_summary' and target.id|string in s.body %}<li><a href="#s{{ target.id }}">{{ target.title }}</a></li>{% endfor %}</ol>{% endif %}
{% for ex in s.excerpts %}<blockquote>{{ ex }}</blockquote>{% endfor %}</section>{% endfor %}
<h2>Flashcards</h2>{% for c in cards %}<details data-search><summary>{{ c.question }}</summary><p>{{ c.answer }}</p></details>{% endfor %}
{% if questions %}<h2>Practice</h2>{% for q in questions %}<section data-search><h3>{{ q.prompt }}</h3>{% if q.options %}<ol>{% for o in q.options %}<li>{{ o }}</li>{% endfor %}</ol>{% endif %}<details><summary>Show answer</summary><p>{{ q.display_answer }}</p>{% for ex in q.excerpts %}<blockquote>{{ ex.title }} — {{ ex.location }}: {{ ex.text }}</blockquote>{% endfor %}</details></section>{% endfor %}{% endif %}
{% if diagrams %}<h2>Diagrams</h2>{% for d in diagrams %}<section data-search><h3>{{ d.title }}</h3><img style="max-width:100%" src="data:image/svg+xml;base64,{{ d.svg_base64 }}" alt="{{ d.title }}"><pre>{{ d.outline }}</pre></section>{% endfor %}{% endif %}
<script>document.getElementById('q').addEventListener('input',function(e){const q=e.target.value.toLowerCase();document.querySelectorAll('[data-search]').forEach(function(el){el.hidden=!el.textContent.toLowerCase().includes(q)})});window.addEventListener('beforeprint',function(){document.querySelectorAll('details').forEach(function(el){el.dataset.wasOpen=el.open?'yes':'no';el.open=true})});window.addEventListener('afterprint',function(){document.querySelectorAll('details').forEach(function(el){el.open=el.dataset.wasOpen==='yes'})});</script>
</body></html>"""

env = Environment(loader=BaseLoader(), autoescape=select_autoescape(default=True))


def html_export(pack, sections, cards, questions=(), diagrams=()):
    return env.from_string(TEMPLATE).render(
        pack=pack,
        sections=sections,
        cards=cards,
        questions=questions,
        diagrams=diagrams,
    )


def markdown_export(pack, sections, cards, questions=()):
    # Escape raw HTML so opening the Markdown cannot execute source text.
    from html import escape

    lines = ["# " + escape(pack["title"]), ""]
    for section in sections:
        lines.extend(
            ["## " + escape(section["title"]), "", escape(section["body"]), ""]
        )
        lines.extend(
            "> " + escape(ex).replace("\n", "\n> ") for ex in section["excerpts"]
        )
    lines.append("\n## Flashcards\n")
    for card in cards:
        lines.extend(
            [
                "**Q:** " + escape(card["question"]),
                "**A:** " + escape(card["answer"]),
                "",
            ]
        )
    if questions:
        lines.append("\n## Practice\n")
        for q in questions:
            lines.extend(
                [
                    "### " + escape(q["prompt"]),
                    "",
                    *[
                        str(i + 1) + ". " + escape(option)
                        for i, option in enumerate(q["options"])
                    ],
                    "",
                    "<details><summary>Show answer</summary>",
                    "",
                    escape(q["display_answer"]),
                    "",
                    "</details>",
                    "",
                ]
            )
    return "\n".join(lines)
