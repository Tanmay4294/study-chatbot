import difflib
import math
import re

MODES = {
    "beginner": "Explain simply for a first-time learner. Define terms and use an everyday analogy.",
    "technical": "Use precise technical terminology and state assumptions.",
    "teacher": "Teach step by step and end with a check for understanding.",
    "examples": "Lead with concrete examples from the evidence.",
    "exam": "Answer in concise exam-style marked points.",
    "revision": "Provide a concise revision summary with definitions and formulas.",
    "socratic": "Ask guiding questions before revealing the answer from the evidence.",
    "interview": "Give an interview-style answer and suggest follow-up questions.",
}


def diff_versions(old_chunks, new_chunks, threshold=0.6):
    matched = set()
    result = {"added": [], "removed": [], "changed": []}
    for old in old_chunks:
        best = None
        score = 0
        for new in new_chunks:
            if new["id"] in matched:
                continue
            similarity = difflib.SequenceMatcher(None, old["text"], new["text"]).ratio()
            similarity += (
                0.1
                if old.get("section") and old.get("section") == new.get("section")
                else 0
            )
            if similarity > score:
                best, score = new, similarity
        if best and score >= threshold:
            matched.add(best["id"])
            if old["text"] != best["text"]:
                result["changed"].append(
                    {
                        "old": old,
                        "new": best,
                        "diff": [
                            x
                            for x in difflib.ndiff(
                                old["text"].split(), best["text"].split()
                            )
                            if x[:2] in ("+ ", "- ")
                        ],
                    }
                )
        else:
            result["removed"].append(old)
    result["added"] = [item for item in new_chunks if item["id"] not in matched]
    return result


def classify_coverage(scores, full_at=0.65, partial_at=0.35, min_chunks=2):
    strong = sum(score >= full_at for score in scores)
    if strong >= min_chunks:
        return "full"
    if strong or any(score >= partial_at for score in scores):
        return "partial"
    return "missing"


def sigmoid(score):
    return 1 / (1 + math.exp(-max(-50, min(50, score))))


def references(meta):
    authors = meta.get("authors") or []
    missing = [k for k in ("authors", "year", "title") if not meta.get(k)]

    def initials(name):
        return " ".join(part[0].upper() + "." for part in name.split() if part)

    apa_names = [a["family"] + ", " + initials(a.get("given", "")) for a in authors]
    ieee_names = [initials(a.get("given", "")) + " " + a["family"] for a in authors]
    author = (
        ", ".join(apa_names[:-1])
        + (", & " if len(apa_names) > 1 else "")
        + apa_names[-1]
        if apa_names
        else "[Author missing]"
    )
    title = meta.get("title") or "[Title missing]"
    year = str(meta.get("year") or "n.d.")
    venue = meta.get("venue") or ""
    doi = meta.get("doi") or ""
    return {
        "apa": f"{author} ({year}). {title}."
        + (f" {venue}." if venue else "")
        + (f" https://doi.org/{doi}" if doi else ""),
        "ieee": f'[1] {", ".join(ieee_names) or "[Author missing]"}, "{title}," {venue}, {year}.'
        + (f" doi: {doi}." if doi else ""),
        "needs_review": bool(missing),
        "missing": missing,
    }


def validate_actions(items, chunks):
    import dateparser

    output = []
    for item in items:
        chunk = chunks.get(str(item["chunk_id"]))
        quote = item.get("quote", "")
        if not chunk or not quote or quote not in chunk:
            continue
        date_text = item.get("date_text")
        parsed = (
            dateparser.parse(date_text, settings={"PREFER_LOCALE_DATE_ORDER": False})
            if date_text
            else None
        )
        output.append(
            item
            | {
                "due_date": parsed.date().isoformat() if parsed else None,
                "needs_review": bool(date_text and not parsed),
            }
        )
    return output
