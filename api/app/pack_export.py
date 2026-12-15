from html import escape
from jinja2 import Environment, BaseLoader, select_autoescape

TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ pack.title }}</title><style>
body{font:16px/1.55 system-ui,sans-serif;max-width:860px;margin:auto;padding:1rem}
nav a{margin-right:.8rem} details,blockquote,.note-card{border:1px solid #cbd5e1;border-radius:8px;padding:.6rem;margin:.5rem 0}
table{width:100%;border-collapse:collapse;margin:.5rem 0} th,td{border:1px solid #cbd5e1;padding:.4rem;text-align:left}
.badge{display:inline-block;padding:.1rem .45rem;border-radius:999px;font-size:.8rem;background:#e2e8f0;margin-right:.4rem}
section{white-space:pre-wrap} @media print{nav,#q{display:none}details{break-inside:avoid}details:not([open])>*{display:block}}
</style></head><body><h1>{{ pack.title }}</h1><label for="q">Search this pack</label>
<input id="q" type="search"><nav>{% for s in sections %}<a href="#s{{ s.id|default(loop.index) }}">{{ s.title }}</a>{% endfor %}</nav>
{% for s in sections %}<section id="s{{ s.id|default(loop.index) }}" data-search><h2>{{ s.title }}</h2>
{% if s.notes %}
{% if s.notes.one_line %}<p><strong>Summary:</strong> {{ s.notes.one_line.text }}</p>{% endif %}
{% if s.notes.key_points %}<h3>Key Points</h3><ul>{% for p in s.notes.key_points %}<li>{{ p.text }}</li>{% endfor %}</ul>{% endif %}
{% for t in s.notes.tables %}<h3>{{ t.title }}</h3><table><thead><tr>{% for col in t.columns %}<th>{{ col }}</th>{% endfor %}</tr></thead><tbody>{% for row in t.rows %}<tr>{% for cell in row %}<td>{{ cell }}</td>{% endfor %}</tr>{% endfor %}</tbody></table>{% endfor %}
{% if s.notes.terms %}<h3>Key Terms</h3><dl>{% for term in s.notes.terms %}<dt><strong>{{ term.term }}</strong></dt><dd>{{ term.meaning }}</dd>{% endfor %}</dl>{% endif %}
{% if s.notes.steps %}<h3>Steps</h3><ol>{% for st in s.notes.steps %}<li>{{ st.text }}</li>{% endfor %}</ol>{% endif %}
{% if s.notes.formulas %}<h3>Formulas</h3><ul>{% for f in s.notes.formulas %}<li><code>{{ f.text }}</code></li>{% endfor %}</ul>{% endif %}
{% if s.notes.mnemonic %}<div class="note-card"><strong>Mnemonic:</strong> {{ s.notes.mnemonic.text }}</div>{% endif %}
{% if s.notes.exam_tips %}<h3>Exam Tips</h3><ul>{% for tip in s.notes.exam_tips %}<li><span class="badge">{{ tip.priority }}</span>{{ tip.text }}</li>{% endfor %}</ul>{% endif %}
{% else %}<p>{{ s.body }}</p>{% endif %}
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


def _notes_to_markdown(notes: dict) -> list[str]:
    out: list[str] = []
    if notes.get("one_line"):
        out.extend(["**Summary:** " + escape(notes["one_line"]["text"]), ""])
    if notes.get("key_points"):
        out.append("### Key Points")
        out.extend("- " + escape(p["text"]) for p in notes["key_points"])
        out.append("")
    for t in notes.get("tables", []):
        out.extend(["### " + escape(t["title"]), ""])
        out.append("| " + " | ".join(escape(c) for c in t["columns"]) + " |")
        out.append("| " + " | ".join("---" for _ in t["columns"]) + " |")
        for row in t["rows"]:
            out.append("| " + " | ".join(escape(cell) for cell in row) + " |")
        out.append("")
    if notes.get("terms"):
        out.append("### Key Terms")
        out.extend(
            f"- **{escape(term['term'])}**: {escape(term['meaning'])}"
            for term in notes["terms"]
        )
        out.append("")
    if notes.get("steps"):
        out.append("### Steps")
        out.extend(
            f"{i}. {escape(step['text'])}"
            for i, step in enumerate(notes["steps"], 1)
        )
        out.append("")
    if notes.get("formulas"):
        out.append("### Formulas")
        out.extend(f"- `{escape(f['text'])}`" for f in notes["formulas"])
        out.append("")
    if notes.get("mnemonic"):
        out.extend(["**Mnemonic:** " + escape(notes["mnemonic"]["text"]), ""])
    if notes.get("exam_tips"):
        out.append("### Exam Tips")
        out.extend(
            f"- **[{escape(tip['priority'])}]** {escape(tip['text'])}"
            for tip in notes["exam_tips"]
        )
        out.append("")
    return out


def markdown_export(pack, sections, cards, questions=()):
    # Escape raw HTML so opening the Markdown cannot execute source text.
    lines = ["# " + escape(pack["title"]), ""]
    for section in sections:
        lines.extend(["## " + escape(section["title"]), ""])
        if section.get("notes"):
            lines.extend(_notes_to_markdown(section["notes"]))
        else:
            lines.extend([escape(section["body"]), ""])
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
