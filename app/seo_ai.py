"""
Gadget Soko Kenya
=================

Authoritative AI product-content + SEO module.

Provides:

    generate_product_content(prompt)
    analyze_product_seo(product)
    generate_product_seo(product)
    calculate_live_seo_score(...)
    calculate_seo_score(...)

AI:
    GroqCloud

Default model:
    qwen/qwen3.6-27b

IMPORTANT:
The AI generator creates rich ecommerce content with structured
HTML sections.

The deterministic SEO functions do NOT call AI.

AI-generated technical specifications are separated into:

    confirmed specifications
    suggested specifications

Suggested specifications MUST be clearly labelled as suggested
and should be verified before publishing.
"""

import html
import json
import logging
import os
import re

from django.conf import settings
from groq import Groq


logger = logging.getLogger(__name__)


# ============================================================
# CONFIGURATION
# ============================================================

DEFAULT_MODEL = "qwen/qwen3.6-27b"

MAX_COMPLETION_TOKENS = 6000
MAX_PROMPT_CHARS = 7000

# IMPORTANT:
# Groq accepts only:
#   low
#   medium
#   high
#
# We intentionally use "medium".
REASONING_EFFORT = "medium"


# ============================================================
# GROQ CONFIGURATION
# ============================================================

def _get_groq_api_key():
    """
    Get Groq API key.

    Priority:
        1. Django settings.GROQ_API_KEY
        2. Environment variable GROQ_API_KEY
    """

    key = getattr(settings, "GROQ_API_KEY", None)

    if key:
        return str(key).strip()

    key = os.getenv("GROQ_API_KEY")

    if key:
        return key.strip()

    return None


def _get_groq_model():
    """
    Get configured Groq model.

    Priority:
        1. settings.GROQ_MODEL
        2. environment GROQ_MODEL
        3. DEFAULT_MODEL
    """

    model = getattr(settings, "GROQ_MODEL", None)

    if model:
        return str(model).strip()

    model = os.getenv("GROQ_MODEL")

    if model:
        return model.strip()

    return DEFAULT_MODEL


# ============================================================
# TEXT HELPERS
# ============================================================

def _clean_text(value):
    """
    Convert value to clean text.
    """

    if value is None:
        return ""

    if isinstance(value, (dict, list)):
        return json.dumps(
            value,
            ensure_ascii=False
        )

    return str(value).strip()


def _clean_html(value):
    """
    Clean AI-generated HTML.

    Removes dangerous or unwanted constructs.
    """

    value = _clean_text(value)

    if not value:
        return ""

    # Remove markdown code fences
    value = re.sub(
        r"```(?:html|HTML)?",
        "",
        value
    )

    value = value.replace("```", "")

    # Remove document wrappers
    value = re.sub(
        r"</?(?:html|head|body)[^>]*>",
        "",
        value,
        flags=re.IGNORECASE
    )

    # Remove scripts
    value = re.sub(
        r"<script\b[^>]*>.*?</script>",
        "",
        value,
        flags=re.IGNORECASE | re.DOTALL
    )

    # Remove styles
    value = re.sub(
        r"<style\b[^>]*>.*?</style>",
        "",
        value,
        flags=re.IGNORECASE | re.DOTALL
    )

    # Remove inline events
    value = re.sub(
        r"\s+on[a-z]+\s*=\s*(['\"]).*?\1",
        "",
        value,
        flags=re.IGNORECASE | re.DOTALL
    )

    # Remove javascript:
    value = re.sub(
        r"javascript\s*:",
        "",
        value,
        flags=re.IGNORECASE
    )

    # Remove iframe
    value = re.sub(
        r"<iframe\b[^>]*>.*?</iframe>",
        "",
        value,
        flags=re.IGNORECASE | re.DOTALL
    )

    return value.strip()


def _plain_text(value):
    """
    Convert HTML to plain text.
    """

    value = _clean_text(value)

    if not value:
        return ""

    value = re.sub(
        r"<[^>]+>",
        " ",
        value
    )

    value = html.unescape(value)

    value = re.sub(
        r"\s+",
        " ",
        value
    )

    return value.strip()


def _slugify(value):
    """
    Generate SEO-friendly slug.
    """

    value = _plain_text(value).lower()

    value = re.sub(
        r"[^a-z0-9]+",
        "-",
        value
    )

    value = re.sub(
        r"-+",
        "-",
        value
    )

    return value.strip("-")


def normalize_words(value):
    """
    Normalize text into words.
    """

    value = _plain_text(value).lower()

    return re.findall(
        r"[a-z0-9]+",
        value
    )


def keyword_in_text(keyword, text):
    keyword = _clean_text(keyword).lower()
    text = _plain_text(text).lower()

    if not keyword or not text:
        return False

    return keyword in text


def meaningful_text(value, minimum_words=3):
    words = normalize_words(value)

    if len(words) < minimum_words:
        return False

    return len(set(words)) >= 2


def valid_product_name(name):
    name = _clean_text(name)

    if len(name) < 5:
        return False

    words = normalize_words(name)

    if len(words) < 2:
        return False

    if len(set(name.lower().replace(" ", ""))) <= 2:
        return False

    return True


def valid_slug(slug):
    slug = _clean_text(slug).lower()

    if not slug or len(slug) < 3:
        return False

    return bool(
        re.fullmatch(
            r"[a-z0-9]+(?:-[a-z0-9]+)*",
            slug
        )
    )


# ============================================================
# JSON EXTRACTION
# ============================================================

def _extract_json(text):
    """
    Extract JSON object from AI response.

    Handles:
        pure JSON
        fenced JSON
        JSON surrounded by text
    """

    if not text:
        raise ValueError(
            "AI returned an empty response."
        )

    text = str(text).strip()

    # Remove code fences
    text = re.sub(
        r"^```json\s*",
        "",
        text,
        flags=re.IGNORECASE
    )

    text = re.sub(
        r"^```\s*",
        "",
        text
    )

    text = re.sub(
        r"\s*```$",
        "",
        text
    )

    text = text.strip()

    # Direct JSON
    try:
        data = json.loads(text)

        if isinstance(data, dict):
            return data

    except json.JSONDecodeError:
        pass

    # Find object
    start = text.find("{")
    end = text.rfind("}")

    if start >= 0 and end > start:

        candidate = text[start:end + 1]

        try:

            data = json.loads(candidate)

            if isinstance(data, dict):
                return data

        except json.JSONDecodeError as exc:

            logger.error(
                "Malformed AI JSON: %s",
                candidate[:5000]
            )

            raise ValueError(
                "AI returned malformed product data."
            ) from exc

    raise ValueError(
        "AI returned malformed product data."
    )


# ============================================================
# HTML STRUCTURE
# ============================================================

def _ensure_paragraph_wrapped(value):
    """
    Convert plain content into HTML.
    """

    value = _clean_html(value)

    if not value:
        return ""

    block_tags = (
        "p",
        "h2",
        "h3",
        "h4",
        "ul",
        "ol",
        "table",
        "div",
    )

    has_block = any(
        re.search(
            rf"<{tag}[\s>]",
            value,
            flags=re.IGNORECASE
        )
        for tag in block_tags
    )

    if has_block:
        return value

    return f"<p>{value}</p>"


def _ensure_specifications_table(value):
    """
    Ensure specifications are rendered as a table.

    If AI returns an existing table, preserve it.

    Otherwise convert lines such as:

        Processor: Intel Core i5
        RAM: 16GB

    into a table.
    """

    value = _clean_html(value)

    if not value:
        return ""

    if re.search(
        r"<table[\s>]",
        value,
        flags=re.IGNORECASE
    ):
        return value

    plain = _plain_text(value)

    if not plain:
        return ""

    lines = [
        line.strip(" -•\t")
        for line in plain.splitlines()
        if line.strip()
    ]

    if not lines:
        lines = [plain]

    rows = []

    for line in lines:

        if ":" in line:

            label, detail = line.split(
                ":",
                1
            )

        else:

            label = "Detail"
            detail = line

        rows.append(
            "<tr>"
            f"<td>{html.escape(label.strip())}</td>"
            f"<td>{html.escape(detail.strip())}</td>"
            "</tr>"
        )

    return (
        "<table>"
        "<thead>"
        "<tr>"
        "<th>Specification</th>"
        "<th>Details</th>"
        "</tr>"
        "</thead>"
        "<tbody>"
        + "".join(rows)
        + "</tbody>"
        "</table>"
    )


# ============================================================
# FALLBACKS
# ============================================================

def _fallback_short_description(name):

    safe_name = html.escape(name)

    return (
        "<h3>About This Product</h3>"
        f"<p>Discover the "
        f"<strong>{safe_name}</strong> "
        "at Gadget Soko Kenya. "
        "Explore the product details, features, "
        "specifications, benefits and buying information "
        "before placing your order.</p>"
    )


def _fallback_detailed_description(name):

    safe_name = html.escape(name)

    return f"""
<h2>Product Overview</h2>

<p>
The <strong>{safe_name}</strong> is available from
Gadget Soko Kenya. This product page provides useful
information about the product, its features, benefits,
possible applications and buying considerations.
</p>

<h2>Who Is It For?</h2>

<p>
This product may be suitable for customers whose needs
match the product's supplied features and specifications.
Review the available product information before ordering.
</p>

<h2>Key Features</h2>

<ul>
<li>Product information based on the supplied listing.</li>
<li>Clear product details for easier comparison.</li>
<li>Suitable for customers evaluating technology products.</li>
</ul>

<h2>Benefits</h2>

<p>
The main benefits depend on the actual specifications,
features and intended use of the product.
</p>

<h2>Where to Get It</h2>

<p>
The <strong>{safe_name}</strong> is available from
<strong>Gadget Soko Kenya</strong>.
Customers can review the product information and
availability before placing an order.
</p>

<h2>Buying Considerations</h2>

<p>
Before purchasing, confirm the specifications,
compatibility, condition, accessories and other
product details supplied on the listing.
</p>
"""


def _fallback_specifications():

    return """
<table>
<thead>
<tr>
<th>Specification</th>
<th>Details</th>
</tr>
</thead>

<tbody>
<tr>
<td>Product</td>
<td>See product listing</td>
</tr>

<tr>
<td>Specifications</td>
<td>Verify available product information before purchase</td>
</tr>

<tr>
<td>Availability</td>
<td>Subject to current stock</td>
</tr>
</tbody>
</table>
"""


# ============================================================
# NORMALIZE RESULT
# ============================================================

def _normalise_result(data):

    if not isinstance(data, dict):

        raise ValueError(
            "AI response was not a JSON object."
        )

    name = _clean_text(
        data.get("name")
    )

    if not name:

        raise ValueError(
            "AI did not generate a product name."
        )

    result = {

        "name": name,

        "short_description":
            _ensure_paragraph_wrapped(
                data.get(
                    "short_description"
                )
            ),

        "detailed_description":
            _ensure_paragraph_wrapped(
                data.get(
                    "detailed_description"
                )
            ),

        "specifications":
            _ensure_specifications_table(
                data.get(
                    "specifications"
                )
            ),

        "features":
            _clean_html(
                data.get(
                    "features"
                )
            ),

        "benefits":
            _clean_html(
                data.get(
                    "benefits"
                )
            ),

        "seo_title":
            _clean_text(
                data.get(
                    "seo_title"
                )
            ),

        "meta_description":
            _clean_text(
                data.get(
                    "meta_description"
                )
            ),

        "focus_keyword":
            _clean_text(
                data.get(
                    "focus_keyword"
                )
            ),

        "secondary_keywords":
            _clean_text(
                data.get(
                    "secondary_keywords"
                )
            ),

        "search_phrases":
            _clean_text(
                data.get(
                    "search_phrases"
                )
            ),

        "slug":
            _clean_text(
                data.get(
                    "slug"
                )
            ),

        "image_alt_text":
            _clean_text(
                data.get(
                    "image_alt_text"
                )
            ),

        "faq":
            _clean_html(
                data.get(
                    "faq"
                )
            ),

        "buying_guide":
            _clean_html(
                data.get(
                    "buying_guide"
                )
            ),

        "seo_recommendations":
            _clean_html(
                data.get(
                    "seo_recommendations"
                )
            ),
    }

    # --------------------------------------------------------
    # FALLBACKS
    # --------------------------------------------------------

    if not result["short_description"]:

        result["short_description"] = (
            _fallback_short_description(name)
        )

    if not result["detailed_description"]:

        result["detailed_description"] = (
            _fallback_detailed_description(name)
        )

    if not result["specifications"]:

        result["specifications"] = (
            _fallback_specifications()
        )

    if not result["features"]:

        result["features"] = (
            "<h2>Key Features</h2>"
            "<ul>"
            "<li>See supplied product information.</li>"
            "<li>Review specifications before purchase.</li>"
            "</ul>"
        )

    if not result["benefits"]:

        result["benefits"] = (
            "<h2>Benefits</h2>"
            "<p>"
            "Review the supplied product features to "
            "understand how they may fit your needs."
            "</p>"
        )

    if not result["faq"]:

        result["faq"] = (
            "<h2>Frequently Asked Questions</h2>"
            "<h3>Where can I buy this product?</h3>"
            "<p>"
            "The product is available from Gadget Soko Kenya."
            "</p>"
        )

    if not result["buying_guide"]:

        result["buying_guide"] = (
            "<h2>Buying Guide</h2>"
            "<p>"
            "Review the specifications, compatibility, "
            "condition, accessories and availability before "
            "placing your order."
            "</p>"
        )

    if not result["seo_recommendations"]:

        result["seo_recommendations"] = (
            "<h2>SEO Recommendations</h2>"
            "<ul>"
            "<li>Keep the product information accurate.</li>"
            "<li>Use a clear product title.</li>"
            "<li>Keep the product content unique.</li>"
            "</ul>"
        )

    if not result["focus_keyword"]:

        result["focus_keyword"] = name

    if not result["seo_title"]:

        result["seo_title"] = (
            f"Buy {name} in Kenya | Gadget Soko"
        )[:60]

    if not result["meta_description"]:

        result["meta_description"] = (
            f"Buy {name} in Kenya from Gadget Soko. "
            "View features, specifications, benefits, "
            "pricing and product details."
        )[:160]

    if not result["image_alt_text"]:

        result["image_alt_text"] = (
            f"{name} in Kenya"
        )

    result["slug"] = _slugify(
        result["slug"] or name
    )

    return result


# ============================================================
# MASTER AI SYSTEM PROMPT
# ============================================================

PRODUCT_SYSTEM_PROMPT = r"""
You are the senior ecommerce SEO content strategist for
Gadget Soko Kenya.

Your task is to transform administrator-supplied product
information into a comprehensive, useful, search-friendly
product listing.

The content should help Gadget Soko Kenya rank for relevant
Google searches while remaining natural, factual and useful
to real Kenyan shoppers.

============================================================
MOST IMPORTANT RULE — ACCURACY
============================================================

There are TWO categories of product information.

1. CONFIRMED INFORMATION
Information explicitly supplied by the administrator.

2. SUGGESTED INFORMATION
Information that may be reasonable based on the product
model/name/category but was NOT explicitly supplied.

NEVER present suggested technical information as confirmed.

If you infer or suggest a specification, clearly label it:

"Suggested — verify before publishing"

or:

"Not confirmed — verify with manufacturer/supplier"

This is extremely important.

Do NOT fabricate facts.

Do NOT fabricate:

RAM
storage
processor
CPU
GPU
screen size
display resolution
refresh rate
battery capacity
ports
operating system
dimensions
weight
warranty
condition
accessories
certifications
price
stock
reviews
ratings
benchmarks
performance measurements
compatibility
manufacturer claims

============================================================
SPECIFICATION OPTIONS
============================================================

When the administrator provides incomplete specifications,
create a useful specifications section.

Separate specifications into:

CONFIRMED SPECIFICATIONS

and, where useful:

SUGGESTED / VERIFY SPECIFICATIONS

For example:

<h3>Confirmed Specifications</h3>

<table>
...
</table>

<h3>Suggested Specifications to Verify</h3>

<table>
...
</table>

The suggested section may contain reasonable specification
categories that a shopper should verify.

Do NOT invent exact values.

For example, if a laptop model is supplied but RAM is not:

GOOD:

RAM: Not confirmed — verify before publishing.

BAD:

RAM: 16GB

unless 16GB was actually supplied.

============================================================
DETAILED DESCRIPTION
============================================================

The detailed_description MUST be comprehensive.

Use clear HTML subheadings.

Include the following sections whenever relevant:

<h2>Product Overview</h2>

<h2>Who Is It For?</h2>

<h2>Key Features</h2>

<h2>Benefits</h2>

<h2>Performance and Everyday Use</h2>

Only discuss performance that can reasonably be supported
by supplied information.

Do not invent benchmark numbers.

<h2>Design and Build</h2>

Only discuss known or cautiously described characteristics.

<h2>Specifications</h2>

Summarize the important specifications.

<h2>Compatibility</h2>

Only state confirmed compatibility.

If compatibility is unknown, say that it should be verified.

<h2>Why Consider This Product?</h2>

Explain useful reasons based on known features.

<h2>Who Should Consider Alternatives?</h2>

Be honest.

Do not attack competitors.

<h2>Rivals and Alternatives</h2>

Mention relevant alternative product categories,
models or competing options ONLY when they can be identified
without inventing facts.

Do not claim that Gadget Soko's product is better unless
the administrator supplied evidence.

<h2>Where to Get It</h2>

Always mention:

Gadget Soko Kenya

Use natural language such as:

"Available from Gadget Soko Kenya."

"Shop this product from Gadget Soko Kenya."

Do not invent a physical store address.

Do not invent delivery promises.

Do not invent payment methods.

<h2>Buying Considerations</h2>

Explain what customers should verify before purchasing.

============================================================
FEATURES
============================================================

features MUST contain a structured section:

<h2>Key Features</h2>

<ul>
<li>...</li>
</ul>

Use factual information.

============================================================
BENEFITS
============================================================

benefits MUST explain practical customer benefits.

Avoid generic filler.

============================================================
FAQ
============================================================

Create useful search-oriented FAQs.

Use:

<h2>Frequently Asked Questions</h2>

<h3>...</h3>
<p>...</p>

Include questions shoppers might search for.

Examples:

Where can I buy [product] in Kenya?

Is [product] suitable for [confirmed use]?

What specifications should I verify?

What is included with the product?

Only answer facts supported by the administrator information.

If something is unknown, say it should be verified.

============================================================
BUYING GUIDE
============================================================

Create:

<h2>Buying Guide</h2>

Include:

<ul>
<li>...</li>
</ul>

Discuss:

- intended use
- important specifications
- compatibility
- condition
- accessories
- warranty where supplied
- availability
- verification before purchase

============================================================
SEO STRATEGY
============================================================

Create useful SEO information for Kenyan ecommerce searches.

Generate:

seo_title
meta_description
focus_keyword
secondary_keywords
search_phrases
slug
image_alt_text

Use natural search intent.

Potential search intent may include:

product name + Kenya
product name + price in Kenya
buy product name in Kenya
product name Nairobi
product name Kenya
product type Kenya
product type online Kenya

BUT:

Do not keyword stuff.

Do not promise a price unless supplied.

Do not invent Nairobi availability.

============================================================
SEO TITLE
============================================================

Target approximately 45-60 characters.

Include the primary keyword naturally.

============================================================
META DESCRIPTION
============================================================

Target approximately 140-160 characters.

Mention Kenya and Gadget Soko naturally when appropriate.

Do not claim a price if no price was supplied.

============================================================
FOCUS KEYWORD
============================================================

Choose the most commercially useful specific phrase.

Example:

"HP EliteBook 840 G8 laptop"

rather than:

"laptop"

============================================================
SECONDARY KEYWORDS
============================================================

Return comma-separated phrases.

============================================================
SEARCH PHRASES
============================================================

Return comma-separated natural search queries.

============================================================
IMAGE ALT TEXT
============================================================

Create concise descriptive alt text.

Do not keyword stuff.

============================================================
HTML RULES
============================================================

HTML fields:

short_description
detailed_description
specifications
features
benefits
faq
buying_guide
seo_recommendations

Allowed tags:

<p>
<h2>
<h3>
<h4>
<strong>
<em>
<ul>
<ol>
<li>
<table>
<thead>
<tbody>
<tr>
<th>
<td>

Do not use:

Markdown
CSS
JavaScript
script
iframe
forms
images
style attributes

Do not use Markdown code fences.

============================================================
CONTENT QUALITY
============================================================

Write natural human-readable ecommerce content.

Avoid repetitive paragraphs.

Avoid keyword stuffing.

Avoid empty generic statements.

Do not repeat the product name in every sentence.

Use Kenyan ecommerce context naturally.

Gadget Soko Kenya should appear naturally where useful.

============================================================
JSON OUTPUT
============================================================

Your ENTIRE response MUST be ONE VALID JSON OBJECT.

Do not write anything before the JSON.

Do not write anything after the JSON.

Use EXACTLY these keys:

{
    "name": "",
    "short_description": "",
    "detailed_description": "",
    "specifications": "",
    "features": "",
    "benefits": "",
    "seo_title": "",
    "meta_description": "",
    "focus_keyword": "",
    "secondary_keywords": "",
    "search_phrases": "",
    "slug": "",
    "image_alt_text": "",
    "faq": "",
    "buying_guide": "",
    "seo_recommendations": ""
}

All JSON strings must be valid JSON strings.

Escape quotation marks correctly.

Do not include trailing commas.
"""


# ============================================================
# USER PROMPT BUILDER
# ============================================================

def _build_generation_prompt(prompt):

    return f"""
Create a complete SEO-optimized ecommerce product listing
for Gadget Soko Kenya.

Administrator supplied product information:

============================================================
PRODUCT INFORMATION
============================================================

{prompt}

============================================================
REQUIREMENTS
============================================================

Create:

1. Product name
2. Short description
3. Comprehensive detailed description
4. Specifications table
5. Key features
6. Benefits
7. Who the product is for
8. Product use cases where supported
9. Compatibility information
10. Buying considerations
11. Rivals and alternatives where relevant
12. Where to get it — Gadget Soko Kenya
13. FAQ
14. Buying guide
15. SEO recommendations
16. SEO title
17. Meta description
18. Focus keyword
19. Secondary keywords
20. Search phrases
21. SEO slug
22. Image alt text

The detailed description MUST use clear <h2> and <h3>
subheadings.

The content should be comprehensive enough to serve as a
strong ecommerce landing page.

Technical specifications:

- Use confirmed facts when supplied.
- For missing specifications, show them as:
  "Not confirmed — verify before publishing"
- Do not invent exact technical values.

Return ONLY valid JSON.
"""


# ============================================================
# GROQ CALL
# ============================================================

def _call_groq(
    client,
    model,
    system_prompt,
    user_prompt,
):
    """
    Centralized Groq request.

    IMPORTANT:
    No response_format=json_object is used.

    This avoids Groq JSON-schema validation failures.

    reasoning_effort is explicitly valid.
    """

    response = client.chat.completions.create(

        model=model,

        messages=[
            {
                "role": "system",
                "content": system_prompt,
            },
            {
                "role": "user",
                "content": user_prompt,
            },
        ],

        temperature=0.2,

        max_completion_tokens=MAX_COMPLETION_TOKENS,

        # Groq accepts:
        # low / medium / high
        reasoning_effort=REASONING_EFFORT,
    )

    if not response.choices:

        raise ValueError(
            "Groq returned no choices."
        )

    message = response.choices[0].message

    content = getattr(
        message,
        "content",
        None
    )

    if not content:

        raise ValueError(
            "Groq returned an empty response."
        )

    return content


# ============================================================
# AI PRODUCT GENERATION
# ============================================================

def generate_product_content(prompt):
    """
    Generate complete ecommerce product content.

    Uses Groq + Qwen.

    Does NOT use response_format=json_object because
    Groq's strict JSON validation can reject otherwise valid
    generations.

    Instead:

        AI -> JSON text -> _extract_json() -> normalize
    """

    api_key = _get_groq_api_key()

    if not api_key:

        raise ValueError(
            "GROQ_API_KEY is not configured."
        )

    model = _get_groq_model()

    prompt = _clean_text(prompt)

    if not prompt:

        raise ValueError(
            "Please provide product information."
        )

    if len(prompt) > MAX_PROMPT_CHARS:

        logger.warning(
            "Product generation prompt exceeded %s characters. "
            "Truncating.",
            MAX_PROMPT_CHARS,
        )

        prompt = prompt[:MAX_PROMPT_CHARS]

    client = Groq(
        api_key=api_key
    )

    user_prompt = _build_generation_prompt(
        prompt
    )

    try:

        content = _call_groq(
            client=client,
            model=model,
            system_prompt=PRODUCT_SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )

        data = _extract_json(
            content
        )

        return _normalise_result(
            data
        )

    except Exception as exc:

        logger.exception(
            "Groq product generation failed."
        )

        error_text = str(exc).lower()

        # ----------------------------------------------------
        # RATE LIMIT
        # ----------------------------------------------------

        if (
            "rate_limit" in error_text
            or "tokens per minute" in error_text
            or "429" in error_text
            or "tpm" in error_text
        ):

            raise ValueError(
                "Groq rate limit reached. "
                "Please wait a few seconds and try again."
            ) from exc

        # ----------------------------------------------------
        # MODEL
        # ----------------------------------------------------

        if (
            "model_not_found" in error_text
            or "model not found" in error_text
            or "invalid model" in error_text
        ):

            raise ValueError(
                f"The configured Groq model "
                f"'{model}' is unavailable."
            ) from exc

        # ----------------------------------------------------
        # REASONING
        # ----------------------------------------------------

        if (
            "reasoning_effort" in error_text
            or "must be one of" in error_text
        ):

            raise ValueError(
                "Groq rejected the reasoning configuration. "
                "Use reasoning_effort='low', 'medium', or 'high'."
            ) from exc

        # ----------------------------------------------------
        # JSON
        # ----------------------------------------------------

        if (
            "json" in error_text
            or "malformed" in error_text
            or "validate" in error_text
        ):

            raise ValueError(
                "The AI returned invalid product JSON. "
                "Please try generating again."
            ) from exc

        raise ValueError(
            f"AI product generation failed: {exc}"
        ) from exc


# ============================================================
# SEO ANALYZER
# ============================================================

def analyze_product_seo(product):
    """
    Analyze generated or saved product content.

    No AI call.
    """

    def get_field(name, default=""):

        if isinstance(product, dict):

            return _clean_text(
                product.get(
                    name,
                    default
                )
            )

        return _clean_text(
            getattr(
                product,
                name,
                default
            )
        )

    name = get_field("name")

    short_html = _clean_html(
        get_field(
            "short_description"
        )
    )

    detailed_html = _clean_html(
        get_field(
            "detailed_description"
        )
    )

    specifications_html = _clean_html(
        get_field(
            "specifications"
        )
    )

    seo_title = get_field(
        "seo_title"
    )

    meta_description = get_field(
        "meta_description"
    )

    focus_keyword = get_field(
        "focus_keyword"
    )

    slug = get_field(
        "slug"
    )

    short_text = _plain_text(
        short_html
    )

    detailed_text = _plain_text(
        detailed_html
    )

    keyword = focus_keyword.lower().strip()

    checks = {}

    issues = []

    recommendations = []

    score = 0

    def add(
        key,
        points,
        passed,
        issue_msg=None
    ):

        nonlocal score

        checks[key] = bool(
            passed
        )

        if passed:

            score += points

        elif issue_msg:

            issues.append(
                issue_msg
            )

    # --------------------------------------------------------
    # CONTENT
    # --------------------------------------------------------

    add(
        "product_name",
        7,
        bool(name),
        "Product name is missing."
    )

    add(
        "seo_title",
        7,
        30 <= len(seo_title) <= 70,
        "SEO title should be between 30 and 70 characters."
    )

    add(
        "meta_description",
        7,
        120 <= len(meta_description) <= 170,
        "Meta description should be between 120 and 170 characters."
    )

    add(
        "slug",
        5,
        valid_slug(slug),
        "URL slug is missing or invalid."
    )

    add(
        "focus_keyword",
        6,
        bool(keyword),
        "Focus keyword is missing."
    )

    add(
        "short_description",
        6,
        len(short_text.split()) >= 25,
        "Short description should contain more useful information."
    )

    add(
        "detailed_description",
        15,
        len(detailed_text.split()) >= 150,
        "Detailed description should contain at least 150 useful words."
    )

    add(
        "specifications_table",
        6,
        bool(
            re.search(
                r"<table[\s>]",
                specifications_html,
                re.I
            )
        ),
        "Specifications should be presented in a table."
    )

    # --------------------------------------------------------
    # REQUIRED SEO SECTIONS
    # --------------------------------------------------------

    section_checks = {
        "who_is_it_for": r"<h2[^>]*>\s*Who Is It For",
        "features": r"<h2[^>]*>\s*(?:Key )?Features",
        "benefits": r"<h2[^>]*>\s*Benefits",
        "where_to_get": r"<h2[^>]*>\s*Where to Get",
        "buying": r"<h2[^>]*>\s*Buying",
        "faq": r"<h2[^>]*>\s*Frequently Asked Questions",
    }

    for key, pattern in section_checks.items():

        add(
            key,
            3,
            bool(
                re.search(
                    pattern,
                    detailed_html,
                    re.IGNORECASE
                )
                or bool(
                    re.search(
                        pattern,
                        _clean_html(
                            get_field(
                                "faq"
                            )
                        ),
                        re.IGNORECASE
                    )
                )
            ),
            f"Important SEO section missing: {key.replace('_', ' ').title()}."
        )

    # --------------------------------------------------------
    # KEYWORD
    # --------------------------------------------------------

    add(
        "keyword_in_title",
        6,
        bool(keyword)
        and keyword in seo_title.lower(),
        "Focus keyword is missing from SEO title."
    )

    add(
        "keyword_in_meta",
        5,
        bool(keyword)
        and keyword in meta_description.lower(),
        "Focus keyword is missing from meta description."
    )

    add(
        "keyword_in_content",
        7,
        bool(keyword)
        and keyword in (
            short_text
            + " "
            + detailed_text
        ).lower(),
        "Focus keyword is missing from product content."
    )

    add(
        "keyword_in_slug",
        4,
        bool(keyword)
        and _slugify(keyword)
        in slug.lower(),
        "Focus keyword is missing from slug."
    )

    # --------------------------------------------------------
    # GADGET SOKO
    # --------------------------------------------------------

    full_content = (
        detailed_text
        + " "
        + _plain_text(
            get_field("features")
        )
        + " "
        + _plain_text(
            get_field("benefits")
        )
        + " "
        + _plain_text(
            get_field("buying_guide")
        )
    ).lower()

    add(
        "gadget_soko",
        4,
        "gadget soko kenya" in full_content,
        "Mention Gadget Soko Kenya naturally in the product content."
    )

    # --------------------------------------------------------
    # SCORE
    # --------------------------------------------------------

    score = max(
        0,
        min(
            100,
            score
        )
    )

    if score >= 90:

        recommendations.append(
            "Excellent SEO structure. Keep the content accurate, useful and unique."
        )

    elif score >= 75:

        recommendations.append(
            "Good SEO foundation. Improve the remaining failed checks."
        )

    elif score >= 60:

        recommendations.append(
            "Needs improvement. Strengthen the product content and search intent."
        )

    else:

        recommendations.append(
            "Weak SEO structure. Add more useful product information and improve keyword targeting."
        )

    recommendations.extend(
        issues
    )

    return {
        "score": score,
        "issues": issues,
        "recommendations": list(
            dict.fromkeys(
                recommendations
            )
        ),
        "checks": checks,
    }


# ============================================================
# COMPATIBILITY
# ============================================================

def generate_product_seo(product):
    """
    Backward-compatible alias.
    """

    return analyze_product_seo(
        product
    )


# ============================================================
# LIVE SEO SCORE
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
    Deterministic SEO scoring.

    Exactly 100 possible points.
    No AI call.
    """

    name = _clean_text(name)

    category = _clean_text(
        category
    )

    brand = _clean_text(
        brand
    )

    short_description = _plain_text(
        short_description
    )

    description = _plain_text(
        description
    )

    focus_keyword = _clean_text(
        focus_keyword
    )

    seo_title = _clean_text(
        seo_title
    )

    meta_description = _clean_text(
        meta_description
    )

    slug = _clean_text(
        slug
    )

    has_image = bool(
        has_image
    )

    has_specifications = bool(
        has_specifications
    )

    keyword = focus_keyword.lower()

    score = 0

    checks = []

    recommendations = []

    def add(
        key,
        label,
        points,
        passed,
        rec=""
    ):

        nonlocal score

        if passed:
            score += points

        checks.append(
            {
                "key": key,
                "label": label,
                "passed": bool(passed),
                "points": (
                    points
                    if passed
                    else 0
                ),
            }
        )

        if not passed and rec:
            recommendations.append(
                rec
            )

    # --------------------------------------------------------
    # 1. NAME
    # --------------------------------------------------------

    add(
        "name",
        "Product name quality",
        8,
        valid_product_name(name),
        "Use a clear product name containing the model or product type."
    )

    # --------------------------------------------------------
    # 2. CATEGORY
    # --------------------------------------------------------

    add(
        "category",
        "Category selected",
        5,
        bool(category),
        "Select a product category."
    )

    # --------------------------------------------------------
    # 3. BRAND
    # --------------------------------------------------------

    add(
        "brand",
        "Brand selected",
        5,
        bool(brand),
        "Select a product brand."
    )

    # --------------------------------------------------------
    # 4. SHORT DESCRIPTION
    # --------------------------------------------------------

    add(
        "short",
        "Useful short description",
        7,
        meaningful_text(
            short_description,
            5
        ),
        "Write a useful short description."
    )

    # --------------------------------------------------------
    # 5. DESCRIPTION
    # --------------------------------------------------------

    desc_words = normalize_words(
        description
    )

    add(
        "description",
        "Detailed product description",
        10,
        (
            len(desc_words) >= 40
            and len(set(desc_words)) >= 10
        ),
        "Add a detailed product description with useful factual information."
    )

    # --------------------------------------------------------
    # 6. FOCUS KEYWORD
    # --------------------------------------------------------

    keyword_good = (
        len(
            normalize_words(
                focus_keyword
            )
        ) >= 1
        and len(
            focus_keyword
        ) >= 3
    )

    add(
        "keyword",
        "Relevant focus keyword",
        8,
        keyword_good,
        "Choose a specific product search phrase."
    )

    # --------------------------------------------------------
    # 7. KEYWORD NAME
    # --------------------------------------------------------

    add(
        "keyword-name",
        "Keyword appears in product name",
        6,
        (
            keyword_good
            and keyword in name.lower()
        ),
        "Make the focus keyword closely related to the product name."
    )

    # --------------------------------------------------------
    # 8. KEYWORD SHORT
    # --------------------------------------------------------

    add(
        "keyword-short",
        "Keyword appears in short description",
        5,
        (
            keyword_good
            and keyword in short_description.lower()
        ),
        "Mention the focus keyword naturally in the short description."
    )

    # --------------------------------------------------------
    # 9. KEYWORD DESCRIPTION
    # --------------------------------------------------------

    add(
        "keyword-description",
        "Keyword appears in detailed description",
        6,
        (
            keyword_good
            and keyword in description.lower()
        ),
        "Use the focus keyword naturally in the detailed description."
    )

    # --------------------------------------------------------
    # 10. TITLE
    # --------------------------------------------------------

    add(
        "title",
        "SEO title quality",
        5,
        (
            bool(seo_title)
            and meaningful_text(
                seo_title,
                3
            )
        ),
        "Create a descriptive SEO title."
    )

    # --------------------------------------------------------
    # 11. TITLE LENGTH
    # --------------------------------------------------------

    add(
        "title-length",
        "SEO title length",
        4,
        30 <= len(seo_title) <= 60,
        "Aim for an SEO title around 45-60 characters."
    )

    # --------------------------------------------------------
    # 12. KEYWORD TITLE
    # --------------------------------------------------------

    add(
        "keyword-title",
        "Keyword appears in SEO title",
        5,
        (
            keyword_good
            and keyword in seo_title.lower()
        ),
        "Include the focus keyword naturally in the SEO title."
    )

    # --------------------------------------------------------
    # 13. META
    # --------------------------------------------------------

    add(
        "meta",
        "Meta description quality",
        5,
        (
            bool(meta_description)
            and meaningful_text(
                meta_description,
                10
            )
        ),
        "Write a useful meta description."
    )

    # --------------------------------------------------------
    # 14. META LENGTH
    # --------------------------------------------------------

    add(
        "meta-length",
        "Meta description length",
        4,
        120 <= len(meta_description) <= 170,
        "Aim for a meta description around 140-160 characters."
    )

    # --------------------------------------------------------
    # 15. KEYWORD META
    # --------------------------------------------------------

    add(
        "keyword-meta",
        "Keyword appears in meta description",
        4,
        (
            keyword_good
            and keyword in meta_description.lower()
        ),
        "Include the focus keyword naturally in the meta description."
    )

    # --------------------------------------------------------
    # 16. SLUG
    # --------------------------------------------------------

    add(
        "slug",
        "SEO-friendly URL slug",
        4,
        valid_slug(slug),
        "Use a clean lowercase, hyphenated URL slug."
    )

    # --------------------------------------------------------
    # 17. KEYWORD SLUG
    # --------------------------------------------------------

    add(
        "keyword-slug",
        "Keyword appears in slug",
        3,
        (
            keyword_good
            and _slugify(keyword)
            in slug.lower()
        ),
        "Include the focus keyword in the URL slug."
    )

    # --------------------------------------------------------
    # 18. SPECIFICATIONS
    # --------------------------------------------------------

    add(
        "specifications",
        "Product specifications provided",
        3,
        has_specifications,
        "Add useful product specifications."
    )

    # --------------------------------------------------------
    # 19. IMAGE
    # --------------------------------------------------------

    add(
        "image",
        "Product image uploaded",
        3,
        has_image,
        "Add at least one product image."
    )

    # --------------------------------------------------------
    # FINAL
    # --------------------------------------------------------

    score = max(
        0,
        min(
            100,
            score
        )
    )

    if score >= 90:
        rating = "Excellent"

    elif score >= 75:
        rating = "Good"

    elif score >= 60:
        rating = "Needs Improvement"

    elif score >= 40:
        rating = "Weak"

    else:
        rating = "Poor"

    return {
        "score": score,
        "rating": rating,
        "checks": checks,
        "recommendations": list(
            dict.fromkeys(
                recommendations
            )
        ),
    }


# ============================================================
# BACKWARD COMPATIBILITY
# ============================================================

def calculate_seo_score(**kwargs):
    """
    Backward-compatible wrapper.
    """

    return calculate_live_seo_score(
        **kwargs
    )