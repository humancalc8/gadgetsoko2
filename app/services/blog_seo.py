
import re
from bs4 import BeautifulSoup


def _plain_text(html):
    soup = BeautifulSoup(
        html or "",
        "html.parser"
    )

    return soup.get_text(
        " ",
        strip=True
    )


def _word_count(text):
    return len(
        text.split()
    )


def _keyword_count(text, keyword):
    if not keyword:
        return 0

    return len(
        re.findall(
            re.escape(keyword.lower()),
            text.lower()
        )
    )


def analyze_blog_seo(post):

    content_html = post.content or ""

    text = _plain_text(
        content_html
    )

    title = post.title or ""
    slug = post.slug or ""
    focus = (
        post.focus_keyword or ""
    ).strip()

    meta = (
        post.meta_description or ""
    )

    seo_title = (
        post.seo_title or ""
    )

    soup = BeautifulSoup(
        content_html,
        "html.parser"
    )

    headings = soup.find_all(
        ["h1", "h2", "h3"]
    )

    images = soup.find_all("img")

    links = soup.find_all("a")

    score = 0

    checks = {}

    # =========================================================
    # TITLE
    # =========================================================

    title_ok = bool(title)

    if focus:
        title_ok = (
            focus.lower()
            in title.lower()
        )

    checks["title"] = title_ok

    if title_ok:
        score += 10

    # =========================================================
    # SEO TITLE
    # =========================================================

    seo_title_ok = (
        30 <= len(seo_title) <= 65
    )

    checks["seo_title"] = seo_title_ok

    if seo_title_ok:
        score += 10

    # =========================================================
    # META DESCRIPTION
    # =========================================================

    meta_ok = (
        120 <= len(meta) <= 170
    )

    checks["meta_description"] = meta_ok

    if meta_ok:
        score += 10

    # =========================================================
    # FOCUS KEYWORD
    # =========================================================

    focus_in_content = False

    if focus:
        focus_in_content = (
            focus.lower()
            in text.lower()
        )

    checks["focus_keyword_in_content"] = (
        focus_in_content
    )

    if focus_in_content:
        score += 10

    # =========================================================
    # INTRODUCTION
    # =========================================================

    introduction = text[:500].lower()

    keyword_in_intro = (
        bool(focus)
        and focus.lower()
        in introduction
    )

    checks["focus_keyword_in_introduction"] = (
        keyword_in_intro
    )

    if keyword_in_intro:
        score += 10

    # =========================================================
    # HEADINGS
    # =========================================================

    heading_text = " ".join(
        heading.get_text(
            " ",
            strip=True
        )
        for heading in headings
    )

    keyword_in_heading = (
        bool(focus)
        and focus.lower()
        in heading_text.lower()
    )

    checks["focus_keyword_in_heading"] = (
        keyword_in_heading
    )

    if keyword_in_heading:
        score += 10

    # =========================================================
    # CONTENT LENGTH
    # =========================================================

    words = _word_count(text)

    content_length_ok = (
        words >= 800
    )

    checks["content_length"] = {
        "passed": content_length_ok,
        "word_count": words
    }

    if content_length_ok:
        score += 10

    # =========================================================
    # HEADINGS
    # =========================================================

    heading_structure_ok = (
        len(headings) >= 3
    )

    checks["heading_structure"] = (
        heading_structure_ok
    )

    if heading_structure_ok:
        score += 10

    # =========================================================
    # LINKS
    # =========================================================

    links_ok = (
        len(links) >= 1
    )

    checks["internal_links"] = links_ok

    if links_ok:
        score += 5

    # =========================================================
    # IMAGES
    # =========================================================

    images_ok = (
        len(images) >= 1
    )

    checks["images"] = images_ok

    if images_ok:
        score += 5

    # =========================================================
    # ALT TEXT
    # =========================================================

    alt_count = sum(
        1
        for image in images
        if image.get("alt")
    )

    alt_ok = (
        len(images) == 0
        or alt_count == len(images)
    )

    checks["image_alt_text"] = alt_ok

    if alt_ok:
        score += 5

    # =========================================================
    # SLUG
    # =========================================================

    slug_ok = bool(slug)

    checks["slug"] = slug_ok

    if slug_ok:
        score += 5

    # =========================================================
    # FINAL
    # =========================================================

    score = min(
        score,
        100
    )

    return {
        "score": score,
        "word_count": words,
        "checks": checks,
        "keyword_count": _keyword_count(
            text,
            focus
        ),
        "recommendations": _recommendations(
            checks
        )
    }


def _recommendations(checks):

    recommendations = []

    if not checks.get("title"):
        recommendations.append(
            "Include the focus keyword naturally in the article title."
        )

    if not checks.get("seo_title"):
        recommendations.append(
            "Keep the SEO title approximately 30–65 characters."
        )

    if not checks.get("meta_description"):
        recommendations.append(
            "Write a compelling meta description around 120–170 characters."
        )

    if not checks.get(
        "focus_keyword_in_content"
    ):
        recommendations.append(
            "Use the focus keyword naturally in the article."
        )

    if not checks.get(
        "focus_keyword_in_introduction"
    ):
        recommendations.append(
            "Include the focus keyword naturally in the introduction."
        )

    if not checks.get(
        "focus_keyword_in_heading"
    ):
        recommendations.append(
            "Use the focus keyword or a close semantic variation in a heading."
        )

    if not checks.get(
        "content_length",
        {}
    ).get("passed"):
        recommendations.append(
            "Expand the article with genuinely useful information."
        )

    if not checks.get(
        "heading_structure"
    ):
        recommendations.append(
            "Add more H2/H3 sections to improve structure."
        )

    if not checks.get(
        "internal_links"
    ):
        recommendations.append(
            "Add relevant internal links to products or other articles."
        )

    if not checks.get(
        "images"
    ):
        recommendations.append(
            "Add at least one relevant image."
        )

    if not checks.get(
        "image_alt_text"
    ):
        recommendations.append(
            "Add descriptive ALT text to all article images."
        )

    return recommendations

