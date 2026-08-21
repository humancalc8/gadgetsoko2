import re
from bs4 import BeautifulSoup


def clean_html(text):
    if not text:
        return ""

    return BeautifulSoup(
        text,
        "html.parser"
    ).get_text(" ", strip=True)


def word_count(text):
    text = clean_html(text)

    if not text:
        return 0

    return len(
        re.findall(
            r'\b[\w-]+\b',
            text
        )
    )


def keyword_count(text, keyword):
    if not text or not keyword:
        return 0

    text = clean_html(text).lower()
    keyword = keyword.lower().strip()

    return text.count(keyword)


def calculate_product_seo(product):
    """
    Calculates a deterministic SEO score out of 100.
    """

    score = 0
    issues = []
    passed = []

    name = (product.name or "").strip()
    brand = (
        product.brand.name
        if product.brand
        else ""
    )

    category = (
        product.category.name
        if product.category
        else ""
    )

    short_description = (
        product.short_description or ""
    )

    detailed_description = (
        product.detailed_description or ""
    )

    focus_keyword = (
        product.focus_keyword or ""
    ).strip()

    seo_title = (
        product.seo_title or ""
    ).strip()

    meta_description = (
        product.meta_description or ""
    ).strip()

    # ==========================================
    # 1. PRODUCT NAME — 15
    # ==========================================

    if name:
        score += 10
        passed.append(
            "Product name is present."
        )
    else:
        issues.append(
            "Product name is missing."
        )

    if 20 <= len(name) <= 70:
        score += 5
        passed.append(
            "Product name has a good length."
        )
    else:
        issues.append(
            "Product name should ideally be between 20 and 70 characters."
        )

    # ==========================================
    # 2. BRAND — 5
    # ==========================================

    if brand:
        score += 5
        passed.append(
            "Brand is specified."
        )
    else:
        issues.append(
            "Add a brand."
        )

    # ==========================================
    # 3. CATEGORY — 5
    # ==========================================

    if category:
        score += 5
        passed.append(
            "Category is specified."
        )
    else:
        issues.append(
            "Add a product category."
        )

    # ==========================================
    # 4. FOCUS KEYWORD — 10
    # ==========================================

    if focus_keyword:
        score += 5
        passed.append(
            "Focus keyword is defined."
        )

        combined_text = " ".join([
            name,
            short_description,
            detailed_description,
            seo_title,
            meta_description,
        ])

        count = keyword_count(
            combined_text,
            focus_keyword
        )

        if count >= 2:
            score += 5
            passed.append(
                "Focus keyword is used naturally."
            )
        else:
            issues.append(
                "Use the focus keyword naturally in the product content."
            )

    else:
        issues.append(
            "Add a focus keyword."
        )

    # ==========================================
    # 5. SHORT DESCRIPTION — 15
    # ==========================================

    short_words = word_count(
        short_description
    )

    if short_description:
        score += 8
        passed.append(
            "Short description is present."
        )

        if 20 <= short_words <= 60:
            score += 7
            passed.append(
                "Short description has a good length."
            )
        else:
            issues.append(
                "Short description should contain useful descriptive content."
            )

    else:
        issues.append(
            "Add a short description."
        )

    # ==========================================
    # 6. DETAILED DESCRIPTION — 20
    # ==========================================

    detailed_words = word_count(
        detailed_description
    )

    if detailed_description:
        score += 10
        passed.append(
            "Detailed description is present."
        )

        if detailed_words >= 300:
            score += 10
            passed.append(
                "Detailed description contains substantial content."
            )

        elif detailed_words >= 150:
            score += 5
            issues.append(
                "Detailed description could be more comprehensive."
            )

        else:
            issues.append(
                "Detailed description is too short."
            )

    else:
        issues.append(
            "Add a detailed product description."
        )

    # ==========================================
    # 7. KEYWORD PLACEMENT — 10
    # ==========================================

    if focus_keyword:

        keyword_lower = focus_keyword.lower()

        name_lower = name.lower()
        short_lower = clean_html(
            short_description
        ).lower()

        detailed_lower = clean_html(
            detailed_description
        ).lower()

        if keyword_lower in name_lower:
            score += 4
            passed.append(
                "Focus keyword appears in product name."
            )
        else:
            issues.append(
                "Add the focus keyword to the product name where natural."
            )

        if keyword_lower in short_lower:
            score += 3
            passed.append(
                "Focus keyword appears in short description."
            )
        else:
            issues.append(
                "Use the focus keyword in the short description."
            )

        if keyword_lower in detailed_lower:
            score += 3
            passed.append(
                "Focus keyword appears in detailed description."
            )
        else:
            issues.append(
                "Use the focus keyword in the detailed description."
            )

    # ==========================================
    # 8. CONTENT QUALITY — 5
    # ==========================================

    if detailed_words >= 150 and short_words >= 20:
        score += 5
        passed.append(
            "Product contains useful descriptive content."
        )
    else:
        issues.append(
            "Improve the overall product content."
        )

    # ==========================================
    # 9. SEO TITLE — 5
    # ==========================================

    if seo_title:
        if 30 <= len(seo_title) <= 65:
            score += 5
            passed.append(
                "SEO title has a good length."
            )
        else:
            issues.append(
                "SEO title should ideally be between 30 and 65 characters."
            )
    else:
        issues.append(
            "Add an SEO title."
        )

    # ==========================================
    # 10. META DESCRIPTION — 5
    # ==========================================

    if meta_description:

        if 120 <= len(meta_description) <= 170:
            score += 5
            passed.append(
                "Meta description has a good length."
            )
        else:
            issues.append(
                "Meta description should ideally be around 120–170 characters."
            )

    else:
        issues.append(
            "Add a meta description."
        )

    score = min(
        max(score, 0),
        100
    )

    if score >= 90:
        grade = "Excellent"
    elif score >= 75:
        grade = "Good"
    elif score >= 60:
        grade = "Needs Improvement"
    else:
        grade = "Poor"

    return {
        "score": score,
        "grade": grade,
        "passed": passed,
        "issues": issues,
        "word_count": {
            "short_description": short_words,
            "detailed_description": detailed_words,
        },
        "keyword": focus_keyword,
    }