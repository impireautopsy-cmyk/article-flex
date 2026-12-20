#!/usr/bin/env python3
"""KB books agent.

Finds new public-domain books on Project Gutenberg, writes draft pages to
drafts/, and publishes only the drafts listed in agent/approved.txt.
Uses only the Python standard library.
"""
import html
import json
import os
import re
import shutil
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_FILE = os.path.join(ROOT, "agent", "state.json")
APPROVED_FILE = os.path.join(ROOT, "agent", "approved.txt")
DRAFTS_DIR = os.path.join(ROOT, "drafts")
BOOKS_DIR = os.path.join(ROOT, "books")

LIST_URL = "https://www.gutenberg.org/ebooks/search/?sort_order=downloads"
TEXT_URL = "https://www.gutenberg.org/cache/epub/{id}/pg{id}.txt"
USER_AGENT = "ArticleFlexBot/0.1"
MAX_NEW_PER_RUN = 5
EXCERPT_WORDS = 1200

# Known opening phrases, used when the front matter is hard to separate.
START_PHRASES = {"2701": "Call me Ishmael."}

HEADING_RE = re.compile(r"^\s*(CHAPTER|Chapter|Letter|LETTER|BOOK|Book|PART|Part)\s+[\w.]+", re.M)
# Matches Gutenberg notes such as [Illustration: ...] and [_Copyright 1894 ..._],
# including notes that run across several lines.
BRACKET_NOTE_RE = re.compile(r"\[_?(Illustration|Copyright)[^\]]*\]")

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title} | Article Flex</title>
  <link rel="stylesheet" href="../style.css">
</head>
<body>
  <header class="site-header">
    <a class="logo" href="../index.html">Article Flex</a>
    <nav>
      <a href="../index.html#news">News</a>
      <a href="../index.html#entertainment">Entertainment</a>
      <a href="../books/index.html">Books</a>
      <a href="../about.html">About</a>
      <a href="../contact.html">Contact</a>
    </nav>
  </header>

  <main>
    <h1>{title}</h1>
    <p class="byline">By {author}</p>
    <p>Source: <a href="https://www.gutenberg.org/ebooks/{book_id}">Project Gutenberg, ebook #{book_id}</a></p>
{paragraphs}
    <p class="note">This text is in the public domain in the United States. Copyright rules differ in other countries, so check your local law before reusing it.</p>
  </main>

  <footer class="site-footer">
    <a href="../about.html">About</a>
    <a href="../contact.html">Contact</a>
    <a href="../privacy.html">Privacy</a>
    <p>&copy; 2026 Article Flex</p>
  </footer>
</body>
</html>
"""

INDEX_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Books | Article Flex</title>
  <link rel="stylesheet" href="../style.css">
</head>
<body>
  <header class="site-header">
    <a class="logo" href="../index.html">Article Flex</a>
    <nav>
      <a href="../index.html#news">News</a>
      <a href="../index.html#entertainment">Entertainment</a>
      <a href="index.html">Books</a>
      <a href="../about.html">About</a>
      <a href="../contact.html">Contact</a>
    </nav>
  </header>

  <main>
    <h1>Books</h1>
    <ul>
{items}
    </ul>
  </main>

  <footer class="site-footer">
    <a href="../about.html">About</a>
    <a href="../contact.html">Contact</a>
    <a href="../privacy.html">Privacy</a>
    <p>&copy; 2026 Article Flex</p>
  </footer>
</body>
</html>
"""


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read().decode("utf-8", errors="replace")


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"seen": []}


def save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def slugify(text):
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:60] or "book"


def meta(text, field):
    m = re.search(r"^" + field + r":\s*(.+)$", text, re.M)
    return m.group(1).strip() if m else "Unknown"


def is_prose(paragraph):
    """True for a real text paragraph, not a table of contents or index."""
    words = paragraph.split()
    if len(words) < 40:
        return False
    capitalized = sum(1 for w in words if w.isupper() and len(w) > 1)
    return capitalized / len(words) < 0.2


def is_heading(paragraph):
    """True for a paragraph made only of chapter or letter headings."""
    lines = [l.strip() for l in paragraph.split("\n") if l.strip()]
    return bool(lines) and all(HEADING_RE.match(l) for l in lines)


def clean_paragraph(paragraph):
    """Tidy one paragraph's lines. Returns an empty string if nothing readable is left."""
    lines = [l.strip() for l in paragraph.split("\n") if l.strip()]
    result = "\n".join(lines)
    if not re.search(r"[A-Za-z]", result):
        return ""
    return result


def format_para(paragraph):
    """Keep line breaks for verse, join hard-wrapped prose, and turn _italic_ into <em>."""
    lines = [line.strip() for line in paragraph.split("\n") if line.strip()]
    if len(lines) > 1 and sum(len(l) for l in lines) / len(lines) < 55:
        joined = "<br>\n      ".join(html.escape(l) for l in lines)
    else:
        joined = html.escape(" ".join(lines))
    return re.sub(r"_([^_<>]+?)_", r"<em>\1</em>", joined)


def excerpt(text, book_id=""):
    start = re.search(r"\*\*\*\s*START OF.*?\*\*\*", text, re.S)
    end = re.search(r"\*\*\*\s*END OF.*?\*\*\*", text, re.S)
    body = text
    if start:
        body = text[start.end():end.start() if end else len(text)]

    phrase = START_PHRASES.get(book_id)
    started = False
    if phrase and phrase in body:
        body = body[body.index(phrase):]
        started = True

    # Remove notes from the whole text first, so notes that span paragraphs are fully removed.
    body = BRACKET_NOTE_RE.sub("", body)

    raw = [p.strip() for p in re.split(r"\n\s*\n", body)]
    raw = [clean_paragraph(p) for p in raw if p.strip()]
    raw = [p for p in raw if p]

    chosen, words, after_heading = [], 0, False
    for p in raw:
        if is_heading(p):
            after_heading = True
            continue
        if not started:
            if not (after_heading and is_prose(p)):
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


def write_draft(slug, content):
    os.makedirs(DRAFTS_DIR, exist_ok=True)
    with open(os.path.join(DRAFTS_DIR, slug + ".html"), "w", encoding="utf-8") as f:
        f.write(content)


def read_approved():
    if not os.path.exists(APPROVED_FILE):
        return []
    with open(APPROVED_FILE, encoding="utf-8") as f:
        lines = [line.strip() for line in f]
    return [line for line in lines if line and not line.startswith("#")]


def publish_approved():
    os.makedirs(BOOKS_DIR, exist_ok=True)
    for slug in read_approved():
        src = os.path.join(DRAFTS_DIR, slug + ".html")
        dst = os.path.join(BOOKS_DIR, slug + ".html")
        if os.path.exists(src) and not os.path.exists(dst):
            shutil.copyfile(src, dst)
            print("published", slug)


def rebuild_index():
    os.makedirs(BOOKS_DIR, exist_ok=True)
    items = []
    for name in sorted(os.listdir(BOOKS_DIR)):
        if name.endswith(".html") and name != "index.html":
            with open(os.path.join(BOOKS_DIR, name), encoding="utf-8") as f:
                m = re.search(r"<h1>(.*?)</h1>", f.read())
            title = m.group(1) if m else name
            items.append(f'      <li><a href="{name}">{title}</a></li>')
    if not items:
        items.append("      <li>Books will appear here soon.</li>")
    with open(os.path.join(BOOKS_DIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(INDEX_PAGE.format(items="\n".join(items)))


def main():
    state = load_state()
    seen = set(state["seen"])

    listing = fetch(LIST_URL)
    new_ids = []
    for book_id in re.findall(r'href="/ebooks/(\d+)"', listing):
        if book_id not in seen and book_id not in new_ids:
            new_ids.append(book_id)
    print(f"found {len(new_ids)} new book ids, {len(seen)} already seen")

    for book_id in new_ids[:MAX_NEW_PER_RUN]:
        seen.add(book_id)
        try:
            text = fetch(TEXT_URL.format(id=book_id))
        except Exception as err:
            print(f"skip {book_id}: {err}")
            continue
        paragraphs = excerpt(text, book_id)
        if not paragraphs:
            print(f"skip {book_id}: no readable text")
            continue
        title = meta(text, "Title")
        author = meta(text, "Author")
        slug = f"{book_id}-{slugify(title)}"
        write_draft(slug, render_page(book_id, title, author, paragraphs))
        print("drafted", slug)

    state["seen"] = sorted(seen)
    save_state(state)
    publish_approved()
    rebuild_index()


if __name__ == "__main__":
    main()
