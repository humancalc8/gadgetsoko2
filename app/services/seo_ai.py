# app/seo_ai.py

import json
import re
import unicodedata
from html import unescape

from django.conf import settings

try:
    from groq import Groq
except ImportError:
    Groq = None


# ============================================================
# TEXT HELPERS
# ============================================================

def clean_text(value):
    """
    Convert any value into clean plain text.
    """
    if value is None:
        return ""

    value = str(value)

    value = unescape(value)

    # Remove HTML tags
    value = re.sub(r"<[^>]+>", " ", value)

    # Normalize whitespace
    value = re.sub(r"\s+", " ", value)

    return value.strip()


def strip_html(value):
    return clean_text(value)


def normalize_for_search(value):
    """
    Normalize text for keyword comparison.
    """
    value = clean_text(value).lower()

    value = unicodedata.normalize(
        "NFKD",
        value
    ).encode(
        "ascii",
        "ignore"
    ).decode(
        "ascii"
    )

    value = re.sub(r"[^a-z0-9\s-]", " ", value)

    value = re.sub(r"\s+", " ", value)

    return value.strip()


def contains_keyword(text, keyword):
    """
    Case-insensitive natural keyword check.
    """
    text = normalize_for_search(text)
    keyword = normalize_for_search(keyword)

    if not text or not keyword:
        return False

    return keyword in text


def word_count(value):
    return len(
        re.findall(
            r"\b[\w'-]+\b",
            clean_text(value),
            flags=re.UNICODE
        )
    )


def slugify_text(value):
    value = normalize_for_search(value)
    value = re.sub(r"\s+", "-", value)
    value = re.sub(r"-+", "-", value)
    return value.strip("-")


# ============================================================
# RATING
# ============================================================

def seo_rating(score):
    score = int(score)

    if score >= 90:
        return "Excellent"

    if score >= 75:
        return "Good"

    if score >= 60:
        return "Needs Improvement"

    if score >= 40:
        return "Weak"

    return "Poor"


# ============================================================
# LIVE SEO ANALYZER
#
# IMPORTANT:
# This function does NOT use Groq.
# It analyzes the actual product fields supplied to it.
# ============================================================

def calculate_live_seo_score(
    *,
    name="",
    category="",
    brand="",
    short_description="",
    description="",
    focus_keyword="",
    seo_title="",
    meta_description="",
    slug="",
    has_image=False,
    has_specifications=False,
):
    """
    Deterministic 100-point product SEO analyzer.

    This is the single source of truth for:
        - Add Product live SEO
        - AI-generated products
        - Future Edit Product SEO
        - Product dashboard SEO score
    """

    name = clean_text(name)
    category = clean_text(category)
    brand = clean_text(brand)
    short_description = clean_text(short_description)
    description = strip_html(description)
    focus_keyword = clean_text(focus_keyword)
    seo_title = clean_text(seo_title)
    meta_description = clean_text(meta_description)
    slug = clean_text(slug)

    checks = []
    recommendations = []

    score = 0

    # ========================================================
    # 1. PRODUCT NAME — 7
    # ========================================================

    passed = bool(name)

    checks.append({
        "label": "Product name",
        "passed": passed,
        "points": 7,
        "earned": 7 if passed else 0,
    })

    if passed:
        score += 7
    else:
        recommendations.append(
            "Add a clear product name containing the actual model or product identity."
        )

    # ========================================================
    # 2. CATEGORY — 4
    # ========================================================

    passed = bool(category)

    checks.append({
        "label": "Category",
        "passed": passed,
        "points": 4,
        "earned": 4 if passed else 0,
    })

    if passed:
        score += 4
    else:
        recommendations.append(
            "Assign the product to the most relevant category."
        )

    # ========================================================
    # 3. BRAND — 4
    # ========================================================

    passed = bool(brand)

    checks.append({
        "label": "Brand",
        "passed": passed,
        "points": 4,
        "earned": 4 if passed else 0,
    })

    if passed:
        score += 4
    else:
        recommendations.append(
            "Add the product brand."
        )

    # ========================================================
    # 4. SHORT DESCRIPTION — 6
    # ========================================================

    short_words = word_count(short_description)

    passed = 20 <= short_words <= 100

    checks.append({
        "label": "Short description",
        "passed": passed,
        "points": 6,
        "earned": 6 if passed else 0,
    })

    if passed:
        score += 6
    elif not short_description:
        recommendations.append(
            "Add a concise short description of approximately 20–100 words."
        )
    elif short_words < 20:
        recommendations.append(
            "Make the short description more useful by adding important product details."
        )
    else:
        recommendations.append(
            "Shorten the short description so it stays focused and useful."
        )

    # ========================================================
    # 5. DETAILED DESCRIPTION — 10
    # ========================================================

    description_words = word_count(description)

    passed = description_words >= 150

    checks.append({
        "label": "Detailed description",
        "passed": passed,
        "points": 10,
        "earned": 10 if passed else 0,
    })

    if passed:
        score += 10
    else:
        recommendations.append(
            "Expand the detailed description to at least 150 useful words."
        )

    # ========================================================
    # 6. FOCUS KEYWORD — 7
    # ========================================================

    passed = bool(focus_keyword)

    checks.append({
        "label": "Focus keyword",
        "passed": passed,
        "points": 7,
        "earned": 7 if passed else 0,
    })

    if passed:
        score += 7
    else:
        recommendations.append(
            "Choose a specific focus keyword or search phrase for the product."
        )

    # ========================================================
    # 7. KEYWORD IN PRODUCT NAME — 6
    # ========================================================

    passed = (
        bool(focus_keyword)
        and contains_keyword(name, focus_keyword)
    )

    checks.append({
        "label": "Keyword in product name",
        "passed": passed,
        "points": 6,
        "earned": 6 if passed else 0,
    })

    if passed:
        score += 6
    elif focus_keyword:
        recommendations.append(
            "Include the focus keyword naturally in the product name."
        )

    # ========================================================
    # 8. KEYWORD IN SHORT DESCRIPTION — 5
    # ========================================================

    passed = (
        bool(focus_keyword)
        and contains_keyword(
            short_description,
            focus_keyword
        )
    )

    checks.append({
        "label": "Keyword in short description",
        "passed": passed,
        "points": 5,
        "earned": 5 if passed else 0,
    })

    if passed:
        score += 5
    elif focus_keyword:
        recommendations.append(
            "Use the focus keyword naturally in the short description."
        )

    # ========================================================
    # 9. KEYWORD IN DETAILED DESCRIPTION — 6
    # ========================================================

    passed = (
        bool(focus_keyword)
        and contains_keyword(
            description,
            focus_keyword
        )
    )

    checks.append({
        "label": "Keyword in detailed description",
        "passed": passed,
        "points": 6,
        "earned": 6 if passed else 0,
    })

    if passed:
        score += 6
    elif focus_keyword:
        recommendations.append(
            "Mention the focus keyword naturally in the detailed description."
        )

    # ========================================================
    # 10. KEYWORD IN SLUG — 4
    # ========================================================

    passed = (
        bool(focus_keyword)
        and contains_keyword(
            slug.replace("-", " "),
            focus_keyword
        )
    )

    checks.append({
        "label": "Keyword in URL slug",
        "passed": passed,
        "points": 4,
        "earned": 4 if passed else 0,
    })

    if passed:
        score += 4
    elif focus_keyword:
        recommendations.append(
            "Include the focus keyword in the product URL slug."
        )

    # ========================================================
    # 11. SEO TITLE EXISTS — 6
    # ========================================================

    passed = bool(seo_title)

    checks.append({
        "label": "SEO title",
        "passed": passed,
        "points": 6,
        "earned": 6 if passed else 0,
    })

    if passed:
        score += 6
    else:
        recommendations.append(
            "Add a dedicated SEO title."
        )

    # ========================================================
    # 12. SEO TITLE LENGTH — 4
    # ========================================================

    title_length = len(seo_title)

    passed = 50 <= title_length <= 60

    checks.append({
        "label": "SEO title length",
        "passed": passed,
        "points": 4,
        "earned": 4 if passed else 0,
    })

    if passed:
        score += 4
    elif title_length == 0:
        recommendations.append(
            "Create an SEO title of approximately 50–60 characters."
        )
    elif title_length < 50:
        recommendations.append(
            "Make the SEO title more descriptive; aim for approximately 50–60 characters."
        )
    else:
        recommendations.append(
            "Shorten the SEO title to approximately 50–60 characters."
        )

    # ========================================================
    # 13. KEYWORD IN SEO TITLE — 5
    # ========================================================

    passed = (
        bool(focus_keyword)
        and contains_keyword(
            seo_title,
            focus_keyword
        )
    )

    checks.append({
        "label": "Keyword in SEO title",
        "passed": passed,
        "points": 5,
        "earned": 5 if passed else 0,
    })

    if passed:
        score += 5
    elif focus_keyword and seo_title:
        recommendations.append(
            "Place the focus keyword naturally in the SEO title."
        )

    # ========================================================
    # 14. META DESCRIPTION EXISTS — 5
    # ========================================================

    passed = bool(meta_description)

    checks.append({
        "label": "Meta description",
        "passed": passed,
        "points": 5,
        "earned": 5 if passed else 0,
    })

    if passed:
        score += 5
    else:
        recommendations.append(
            "Add a useful meta description."
        )

    # ========================================================
    # 15. META DESCRIPTION LENGTH — 4
    # ========================================================

    meta_length = len(meta_description)

    passed = 140 <= meta_length <= 160

    checks.append({
        "label": "Meta description length",
        "passed": passed,
        "points": 4,
        "earned": 4 if passed else 0,
    })

    if passed:
        score += 4
    elif meta_length == 0:
        recommendations.append(
            "Write a meta description of approximately 140–160 characters."
        )
    elif meta_length < 140:
        recommendations.append(
            "Make the meta description more descriptive; aim for approximately 140–160 characters."
        )
    else:
        recommendations.append(
            "Shorten the meta description to approximately 140–160 characters."
        )

    # ========================================================
    # 16. KEYWORD IN META DESCRIPTION — 5
    # ========================================================

    passed = (
        bool(focus_keyword)
        and contains_keyword(
            meta_description,
            focus_keyword
        )
    )

    checks.append({
        "label": "Keyword in meta description",
        "passed": passed,
        "points": 5,
        "earned": 5 if passed else 0,
    })

    if passed:
        score += 5
    elif focus_keyword and meta_description:
        recommendations.append(
            "Include the focus keyword naturally in the meta description."
        )

    # ========================================================
    # 17. PRODUCT IMAGE — 4
    # ========================================================

    passed = bool(has_image)

    checks.append({
        "label": "Product image",
        "passed": passed,
        "points": 4,
        "earned": 4 if passed else 0,
    })

    if passed:
        score += 4
    else:
        recommendations.append(
            "Add at least one high-quality product image."
        )

    # ========================================================
    # 18. CONTENT LENGTH — 5
    # ========================================================

    passed = description_words >= 250

    checks.append({
        "label": "Content depth",
        "passed": passed,
        "points": 5,
        "earned": 5 if passed else 0,
    })

    if passed:
        score += 5
    else:
        recommendations.append(
            "Add more useful product information. Aim for 250+ words when appropriate."
        )

    # ========================================================
    # 19. NATURAL KEYWORD USAGE — 3
    # ========================================================

    keyword_occurrences = 0

    if focus_keyword:
        normalized_description = normalize_for_search(description)
        normalized_keyword = normalize_for_search(focus_keyword)

        if normalized_keyword:
            keyword_occurrences = normalized_description.count(
                normalized_keyword
            )

    passed = (
        bool(focus_keyword)
        and 1 <= keyword_occurrences <= 8
    )

    checks.append({
        "label": "Natural keyword usage",
        "passed": passed,
        "points": 3,
        "earned": 3 if passed else 0,
    })

    if passed:
        score += 3
    elif focus_keyword and keyword_occurrences == 0:
        recommendations.append(
            "Use the focus keyword naturally in the detailed content."
        )
    elif keyword_occurrences > 8:
        recommendations.append(
            "Reduce repeated use of the focus keyword to avoid keyword stuffing."
        )

    # ========================================================
    # 20. SPECIFICATIONS — 2
    # ========================================================

    passed = bool(has_specifications)

    checks.append({
        "label": "Product specifications",
        "passed": passed,
        "points": 2,
        "earned": 2 if passed else 0,
    })

    if passed:
        score += 2
    else:
        recommendations.append(
            "Add useful product specifications where applicable."
        )

    # ========================================================
    # SAFETY CLAMP
    # ========================================================

    score = max(
        0,
        min(
            100,
            int(score)
        )
    )

    # Remove duplicate recommendations
    unique_recommendations = []

    for recommendation in recommendations:
        if recommendation not in unique_recommendations:
            unique_recommendations.append(
                recommendation
            )

    return {
        "score": score,
        "rating": seo_rating(score),
        "checks": checks,
        "recommendations": unique_recommendations[:10],
        "stats": {
            "description_words": description_words,
            "short_description_words": short_words,
            "seo_title_length": title_length,
            "meta_description_length": meta_length,
            "keyword_occurrences": keyword_occurrences,
        }
    }


# ============================================================
# COMPATIBILITY WRAPPER
# ============================================================

def analyze_product_seo(
    *,
    name="",
    category="",
    brand="",
    short_description="",
    description="",
    focus_keyword="",
    seo_title="",
    meta_description="",
    slug="",
    has_image=False,
    has_specifications=False,
):
    """
    Public analyzer used by other parts of the application.
    """

    result = calculate_live_seo_score(
        name=name,
        category=category,
        brand=brand,
        short_description=short_description,
        description=description,
        focus_keyword=focus_keyword,
        seo_title=seo_title,
        meta_description=meta_description,
        slug=slug,
        has_image=has_image,
        has_specifications=has_specifications,
    )

    return result


# ============================================================
# GROQ SEO GENERATOR
#
# AI generates SEO fields.
# AI DOES NOT determine the final SEO score.
# ============================================================

def generate_product_seo(
    *,
    name="",
    brand="",
    category="",
    short_description="",
    description="",
    condition="",
    warranty="",
):
    """
    Generate SEO fields using Groq.

    The returned SEO score is calculated locally by the same
    deterministic analyzer used by the live dashboard.
    """

    if Groq is None:
        raise RuntimeError(
            "The groq package is not installed."
        )

    api_key = getattr(
        settings,
        "GROQ_API_KEY",
        None
    )

    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY is not configured."
        )

    name = clean_text(name)
    brand = clean_text(brand)
    category = clean_text(category)
    short_description = clean_text(short_description)
    description = strip_html(description)
    condition = clean_text(condition)
    warranty = clean_text(warranty)

    client = Groq(
        api_key=api_key
    )

    product_information = f"""
Product name:
{name}

Brand:
{brand}

Category:
{category}

Condition:
{condition}

Warranty:
{warranty}

Short description:
{short_description}

Detailed description:
{description[:8000]}
"""

    system_prompt = """
You are an ecommerce SEO specialist for SmartComputersKe,
a Kenyan electronics and computer store.

Generate SEO metadata for the supplied product.

IMPORTANT:
- Do not invent specifications.
- Do not invent prices.
- Do not invent warranties.
- Use only facts supplied by the user.
- Keep the focus keyword natural.
- Do not keyword stuff.
- Write for humans first.

Return ONLY valid JSON.

Required JSON structure:

{
    "focus_keyword": "",
    "seo_title": "",
    "meta_description": "",
    "suggested_slug": ""
}

Rules:

focus_keyword:
- A realistic search phrase a Kenyan customer might use.
- Prefer the actual product/model.

seo_title:
- Approximately 50–60 characters.
- Include the focus keyword naturally.

meta_description:
- Approximately 140–160 characters.
- Include the focus keyword naturally.
- Make it useful and persuasive.

suggested_slug:
- lowercase
- hyphen separated
- concise
- based on product name
- no unnecessary words
"""

    response = client.chat.completions.create(
        model=getattr(
            settings,
            "GROQ_MODEL",
            "llama-3.3-70b-versatile"
        ),
        messages=[
            {
                "role": "system",
                "content": system_prompt
            },
            {
                "role": "user",
                "content": product_information
            }
        ],
        temperature=0.2,
        response_format={
            "type": "json_object"
        }
    )

    raw_content = (
        response.choices[0]
        .message
        .content
    )

    try:
        generated = json.loads(
            raw_content
        )
    except json.JSONDecodeError:
        raise RuntimeError(
            "Groq returned invalid JSON."
        )

    focus_keyword = clean_text(
        generated.get(
            "focus_keyword",
            ""
        )
    )

    seo_title = clean_text(
        generated.get(
            "seo_title",
            ""
        )
    )

    meta_description = clean_text(
        generated.get(
            "meta_description",
            ""
        )
    )

    suggested_slug = slugify_text(
        generated.get(
            "suggested_slug",
            ""
        )
    )

    # ========================================================
    # THE IMPORTANT PART:
    #
    # AI generated fields are now sent through the SAME
    # deterministic analyzer.
    # ========================================================

    score = calculate_live_seo_score(
        name=name,
        category=category,
        brand=brand,
        short_description=short_description,
        description=description,
        focus_keyword=focus_keyword,
        seo_title=seo_title,
        meta_description=meta_description,
        slug=suggested_slug,
        has_image=False,
    )

    return {
        "focus_keyword": focus_keyword,
        "seo_title": seo_title,
        "meta_description": meta_description,
        "suggested_slug": suggested_slug,
        "score": score,
        "analysis": {
            "summary": (
                f"SEO score: {score['score']}/100. "
                f"Rating: {score['rating']}."
            ),
            "recommendations": score[
                "recommendations"
            ],
        }
    }