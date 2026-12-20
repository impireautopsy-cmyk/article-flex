def is_prose(paragraph):
    """True for a real text paragraph, not a table of contents or index."""
    words = paragraph.split()
    if len(words) < 40:
        return False
    capitalized = sum(1 for w in words if w.isupper() and len(w) > 1)
    return capitalized / len(words) < 0.2


def format_para(paragraph):
    """Keep line breaks for verse; join hard-wrapped prose into one line."""
    lines = [line.strip() for line in paragraph.split("\n") if line.strip()]
    if len(lines) > 1 and sum(len(l) for l in lines) / len(lines) < 55:
        return "<br>\n      ".join(html.escape(l) for l in lines)
    return html.escape(" ".join(lines))


def excerpt(text):
    start = re.search(r"\*\*\*\s*START OF.*?\*\*\*", text, re.S)
    end = re.search(r"\*\*\*\s*END OF.*?\*\*\*", text, re.S)
    body = text
    if start:
        body = text[start.end():end.start() if end else len(text)]
    raw = [p.strip() for p in re.split(r"\n\s*\n", body)]
    raw = [p for p in raw if p]
    chosen, words, started = [], 0, False
    for p in raw:
        if not started:
            if not is_prose(p):
                continue
            started = True
        if words >= EXCERPT_WORDS:
            break
        chosen.append(p)
        words += len(p.split())
    return chosen


def render_page(book_id, title, author, paragraphs):
    body = "\n".join(f"    <p>{format_para(p)}</p>" for p in paragraphs)
    return PAGE.format(
        title=html.escape(title),
        author=html.escape(author),
        book_id=book_id,
        paragraphs=body,
    )
