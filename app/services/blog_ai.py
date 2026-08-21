import json
import re

from django.conf import settings
from groq import Groq


# ============================================================
# CONSTANTS
# ============================================================

DEFAULT_MODEL = "openai/gpt-oss-20b"

MAX_PROMPT_LENGTH = 2000
MAX_KEYWORDS = 15
MAX_IMAGES = 10

# First attempt
PRIMARY_MAX_COMPLETION_TOKENS = 4096

# Retry attempt
RETRY_MAX_COMPLETION_TOKENS = 4096

PRIMARY_ARTICLE_WORDS = "450-600"
RETRY_ARTICLE_WORDS = "350-500"


# ============================================================
# JSON CLEANING
# ============================================================

def _clean_json_response(text):
    """
    Clean common formatting problems from AI JSON responses.
    """

    if not text:
        raise RuntimeError(
            "The AI returned an empty response."
        )

    text = str(text).strip()

    # --------------------------------------------------------
    # Remove Markdown code fences
    # --------------------------------------------------------

    if text.startswith("```"):
        text = re.sub(
            r"^```(?:json)?\s*",
            "",
            text,
            flags=re.IGNORECASE,
        )

        text = re.sub(
            r"\s*```$",
            "",
            text,
        )

    text = text.strip()

    # --------------------------------------------------------
    # Sometimes models add text before the JSON object.
    # Try to isolate the outer object.
    # --------------------------------------------------------

    if not text.startswith("{"):
        start = text.find("{")

        if start != -1:
            text = text[start:]

    # --------------------------------------------------------
    # Sometimes models add text after JSON.
    # --------------------------------------------------------

    if not text.endswith("}"):
        end = text.rfind("}")

        if end != -1:
            text = text[:end + 1]

    return text.strip()


# ============================================================
# SAFE JSON PARSER
# ============================================================

def _safe_json_loads(text):
    """
    Convert AI output into a Python dictionary.
    """

    cleaned = _clean_json_response(text)

    try:
        result = json.loads(cleaned)

    except json.JSONDecodeError as exc:

        print(
            "\n=================================================="
        )
        print(
            "BLOG AI JSON ERROR"
        )
        print(
            "=================================================="
        )

        print(
            "RAW RESPONSE:"
        )

        print(
            cleaned
        )

        print(
            "JSON ERROR:"
        )

        print(
            str(exc)
        )

        print(
            "==================================================\n"
        )

        raise RuntimeError(
            "AI returned invalid JSON."
        ) from exc

    if not isinstance(result, dict):

        raise RuntimeError(
            "AI response is not a JSON object."
        )

    return result


# ============================================================
# NORMALIZE AI RESULT
# ============================================================

def _normalize_result(result):
    """
    Guarantee that every expected field exists.

    Fields that the AI does not need to generate are populated
    locally using safe defaults/fallbacks.
    """

    if not isinstance(result, dict):

        raise RuntimeError(
            "AI response must be a JSON object."
        )

    defaults = {
        "title": "",
        "slug": "",
        "excerpt": "",
        "content": "",
        "focus_keyword": "",
        "secondary_keywords": [],
        "search_intent": "",
        "seo_title": "",
        "meta_description": "",
        "og_title": "",
        "og_description": "",
        "twitter_title": "",
        "twitter_description": "",
        "featured_image_alt": "",

        # These are retained for compatibility with the rest
        # of your application.
        "image_captions": [],
        "faq": [],
        "internal_link_suggestions": [],
        "related_product_suggestions": [],
    }

    for key, default in defaults.items():

        if key not in result:
            result[key] = default

    # --------------------------------------------------------
    # Ensure string fields are strings
    # --------------------------------------------------------

    string_fields = [
        "title",
        "slug",
        "excerpt",
        "content",
        "focus_keyword",
        "search_intent",
        "seo_title",
        "meta_description",
        "og_title",
        "og_description",
        "twitter_title",
        "twitter_description",
        "featured_image_alt",
    ]

    for field in string_fields:

        value = result.get(field)

        if value is None:
            result[field] = ""

        elif not isinstance(value, str):
            result[field] = str(value)

    # --------------------------------------------------------
    # Ensure list fields are lists
    # --------------------------------------------------------

    list_fields = [
        "secondary_keywords",
        "image_captions",
        "faq",
        "internal_link_suggestions",
        "related_product_suggestions",
    ]

    for field in list_fields:

        value = result.get(field)

        if not isinstance(value, list):
            result[field] = []

    return result


# ============================================================
# SLUG GENERATOR
# ============================================================

def _make_slug(text):
    """
    Create a clean SEO-friendly slug without requiring
    Django's slugify.
    """

    text = str(text or "").lower()

    text = re.sub(
        r"[^a-z0-9\s-]",
        "",
        text,
    )

    text = re.sub(
        r"[\s_-]+",
        "-",
        text,
    )

    return text.strip("-")


# ============================================================
# TRIM TEXT
# ============================================================

def _trim(text, max_length):
    """
    Safely limit a string to a maximum number of characters.
    """

    if not text:
        return ""

    return str(text).strip()[:max_length]


# ============================================================
# PREPARE KEYWORDS
# ============================================================

def _prepare_keywords(keywords):
    """
    Clean and limit supplied keywords.
    """

    cleaned_keywords = []

    for keyword in keywords or []:

        keyword = str(keyword).strip()

        if not keyword:
            continue

        keyword = _trim(
            keyword,
            100,
        )

        if keyword:
            cleaned_keywords.append(keyword)

    return cleaned_keywords[:MAX_KEYWORDS]


# ============================================================
# PREPARE IMAGE CONTEXT
# ============================================================

def _prepare_image_context(image_context):
    """
    Clean and limit uploaded image context.
    """

    cleaned_images = []

    for image in image_context or []:

        image = str(image).strip()

        if not image:
            continue

        image = _trim(
            image,
            120,
        )

        if image:
            cleaned_images.append(image)

    return cleaned_images[:MAX_IMAGES]


# ============================================================
# SYSTEM PROMPT
# ============================================================

def _build_system_prompt(article_word_range):
    """
    Build the system prompt.

    Important:
    Keep the JSON schema relatively small so the model has more
    completion budget available for the actual article.
    """

    return f"""
You are the SEO content engine for a Kenyan
technology and electronics e-commerce website.

Create a useful, accurate and search-optimized blog article.

IMPORTANT OUTPUT RULES:

Return ONLY one valid JSON object.

Do not use Markdown code fences.

Do not write explanations outside JSON.

Do not use comments.

Use valid JSON syntax.

Use double quotes for JSON strings.

Escape quotation marks correctly inside strings.

The JSON object MUST contain exactly these fields:

{{
  "title": "",
  "slug": "",
  "excerpt": "",
  "content": "",
  "focus_keyword": "",
  "secondary_keywords": [],
  "search_intent": "",
  "seo_title": "",
  "meta_description": "",
  "og_title": "",
  "og_description": "",
  "twitter_title": "",
  "twitter_description": "",
  "featured_image_alt": ""
}}

ARTICLE REQUIREMENTS:

Write approximately {article_word_range} words.

Use HTML in the content field.

Allowed HTML tags:

<p>
<h2>
<h3>
<ul>
<li>
<strong>

Use approximately 3-5 H2 headings.

Use H3 headings only where useful.

Make the article genuinely helpful.

Write for humans first.

Use Kenyan context where appropriate.

Do not invent prices.

Do not invent product specifications.

Do not invent statistics.

Do not make unsupported claims.

Do not fabricate facts.

SEO REQUIREMENTS:

Choose one primary focus keyword.

Use secondary keywords naturally.

Do not keyword stuff.

Create a clean SEO-friendly slug.

Create a compelling SEO title.

Keep the SEO title around 50-60 characters when practical.

Create a natural meta description.

Keep the meta description around 140-160 characters when practical.

Match the user's search intent.

Answer important questions naturally.

Use the focus keyword naturally in the title,
headings and content where appropriate.

Do not force keywords unnaturally.

IMAGE SEO:

Create useful featured image ALT text
containing the main topic naturally.

SOCIAL SEO:

Use the SEO title and meta description as
the basis for Open Graph and Twitter metadata.

IMPORTANT:

The content field must contain valid JSON string content.

Return ONLY the JSON object.
""".strip()


# ============================================================
# USER PROMPT
# ============================================================

def _build_user_prompt(
    prompt,
    keyword_text,
    image_text,
):
    """
    Build the user prompt.
    """

    return f"""
Create an SEO blog article based on this request:

{prompt}

Primary keyword suggestions:

{keyword_text}

Uploaded image filenames/context:

{image_text}

Target audience:

Kenyan consumers interested in:

- smartphones
- computers
- laptops
- electronics
- technology
- accessories
- gadgets

SEO priorities:

1. Search intent
2. Helpful content
3. Strong primary keyword
4. Natural secondary keywords
5. Strong SEO title
6. Strong meta description
7. Clean URL slug
8. Useful headings
9. Kenyan relevance
10. Natural human writing

Return ONLY the requested JSON object.
""".strip()


# ============================================================
# DETECT TOKEN LIMIT ERROR
# ============================================================

def _is_token_limit_error(exc):
    """
    Detect Groq errors caused by the model reaching its
    completion limit before producing valid JSON.
    """

    message = str(exc).lower()

    indicators = [
        "max completion tokens reached",
        "maximum completion tokens",
        "max tokens",
        "failed to generate json",
        "json_validate_failed",
        "before generating a valid document",
    ]

    return any(
        indicator in message
        for indicator in indicators
    )


# ============================================================
# GROQ GENERATION
# ============================================================

def _generate_with_groq(
    client,
    model,
    system_prompt,
    user_prompt,
    max_completion_tokens,
):
    """
    Perform one Groq generation request.
    """

    return client.chat.completions.create(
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

        # Very low temperature makes structured JSON
        # generation more predictable.
        temperature=0.1,

        max_completion_tokens=max_completion_tokens,

        # Hide reasoning where supported by the selected model.
        reasoning_format="hidden",

        response_format={
            "type": "json_object",
        },

        stream=False,
    )


# ============================================================
# READ GROQ RESPONSE
# ============================================================

def _extract_response_content(response):
    """
    Safely extract content from Groq's response.
    """

    try:

        content = (
            response
            .choices[0]
            .message
            .content
        )

    except (
        AttributeError,
        IndexError,
        TypeError,
    ) as exc:

        raise RuntimeError(
            "Groq returned an unexpected response."
        ) from exc

    if not content:

        raise RuntimeError(
            "Groq returned an empty response."
        )

    return content


# ============================================================
# GENERATE BLOG ARTICLE
# ============================================================

def generate_blog_article(
    prompt,
    keywords=None,
    image_context=None,
):
    """
    Generate an SEO-focused blog article using Groq.

    Features:

    - JSON mode
    - Controlled token usage
    - Retry with shorter article if token limit is reached
    - Safe JSON parsing
    - Result normalization
    - SEO fallbacks
    - Backwards-compatible result fields
    """

    # ========================================================
    # NORMALIZE INPUT
    # ========================================================

    prompt = str(prompt or "").strip()

    keywords = keywords or []

    image_context = image_context or []

    if not prompt:

        raise RuntimeError(
            "Please describe the blog article you want."
        )

    # Prevent extremely large admin input from being sent
    # to the AI API.

    prompt = _trim(
        prompt,
        MAX_PROMPT_LENGTH,
    )

    # ========================================================
    # API KEY
    # ========================================================

    api_key = getattr(
        settings,
        "GROQ_API_KEY",
        None,
    )

    if not api_key:

        raise RuntimeError(
            "GROQ_API_KEY is not configured in Django settings."
        )

    # ========================================================
    # MODEL
    # ========================================================

    model = getattr(
        settings,
        "GROQ_MODEL",
        DEFAULT_MODEL,
    )

    if not model:
        model = DEFAULT_MODEL

    # ========================================================
    # CLIENT
    # ========================================================

    client = Groq(
        api_key=api_key,
    )

    # ========================================================
    # KEYWORDS
    # ========================================================

    cleaned_keywords = _prepare_keywords(
        keywords,
    )

    keyword_text = ", ".join(
        cleaned_keywords,
    )

    # ========================================================
    # IMAGE CONTEXT
    # ========================================================

    cleaned_images = _prepare_image_context(
        image_context,
    )

    image_text = ", ".join(
        cleaned_images,
    )

    # ========================================================
    # FIRST ATTEMPT
    # ========================================================

    system_prompt = _build_system_prompt(
        PRIMARY_ARTICLE_WORDS,
    )

    user_prompt = _build_user_prompt(
        prompt=prompt,
        keyword_text=keyword_text,
        image_text=image_text,
    )

    response = None

    try:

        response = _generate_with_groq(
            client=client,
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_completion_tokens=PRIMARY_MAX_COMPLETION_TOKENS,
        )

    except Exception as exc:

        # ====================================================
        # RETRY ONLY FOR JSON/TOKEN-LIMIT FAILURE
        # ====================================================

        if _is_token_limit_error(exc):

            print(
                "\n=================================================="
            )
            print(
                "BLOG AI: FIRST GENERATION HIT TOKEN LIMIT"
            )
            print(
                "Retrying with shorter article..."
            )
            print(
                "==================================================\n"
            )

            retry_system_prompt = _build_system_prompt(
                RETRY_ARTICLE_WORDS,
            )

            retry_user_prompt = _build_user_prompt(
                prompt=prompt,
                keyword_text=keyword_text,
                image_text=image_text,
            )

            try:

                response = _generate_with_groq(
                    client=client,
                    model=model,
                    system_prompt=retry_system_prompt,
                    user_prompt=retry_user_prompt,
                    max_completion_tokens=RETRY_MAX_COMPLETION_TOKENS,
                )

            except Exception as retry_exc:

                print(
                    "\n=================================================="
                )
                print(
                    "GROQ BLOG GENERATION ERROR"
                )
                print(
                    "=================================================="
                )

                print(
                    "MODEL:",
                    model,
                )

                print(
                    "ERROR TYPE:",
                    type(retry_exc).__name__,
                )

                print(
                    "ERROR:",
                    str(retry_exc),
                )

                print(
                    "==================================================\n"
                )

                raise RuntimeError(
                    f"Groq AI generation failed after retry: "
                    f"{retry_exc}"
                ) from retry_exc

        else:

            print(
                "\n=================================================="
            )
            print(
                "GROQ BLOG GENERATION ERROR"
            )
            print(
                "=================================================="
            )

            print(
                "MODEL:",
                model,
            )

            print(
                "ERROR TYPE:",
                type(exc).__name__,
            )

            print(
                "ERROR:",
                str(exc),
            )

            print(
                "==================================================\n"
            )

            raise RuntimeError(
                f"Groq AI generation failed: {exc}"
            ) from exc

    # ========================================================
    # READ RESPONSE
    # ========================================================

    content = _extract_response_content(
        response,
    )

    # ========================================================
    # PARSE JSON
    # ========================================================

    result = _safe_json_loads(
        content,
    )

    # ========================================================
    # NORMALIZE
    # ========================================================

    result = _normalize_result(
        result,
    )

    # ========================================================
    # FALLBACK TITLE
    # ========================================================

    if not result["title"]:

        result["title"] = (
            prompt[:80]
            .strip()
        )

    # ========================================================
    # FALLBACK SLUG
    # ========================================================

    if not result["slug"]:

        result["slug"] = _make_slug(
            result["title"],
        )

    else:

        result["slug"] = _make_slug(
            result["slug"],
        )

    # ========================================================
    # FALLBACK FOCUS KEYWORD
    # ========================================================

    if not result["focus_keyword"]:

        if cleaned_keywords:

            result["focus_keyword"] = (
                cleaned_keywords[0]
            )

        else:

            result["focus_keyword"] = (
                result["title"]
            )

    # ========================================================
    # FALLBACK EXCERPT
    # ========================================================

    if not result["excerpt"]:

        content_text = re.sub(
            r"<[^>]+>",
            " ",
            result["content"],
        )

        content_text = re.sub(
            r"\s+",
            " ",
            content_text,
        ).strip()

        result["excerpt"] = _trim(
            content_text,
            220,
        )

    # ========================================================
    # FALLBACK SEO TITLE
    # ========================================================

    if not result["seo_title"]:

        result["seo_title"] = _trim(
            result["title"],
            60,
        )

    # ========================================================
    # FALLBACK META DESCRIPTION
    # ========================================================

    if not result["meta_description"]:

        result["meta_description"] = _trim(
            result["excerpt"],
            160,
        )

    # ========================================================
    # FALLBACK OG
    # ========================================================

    if not result["og_title"]:

        result["og_title"] = (
            result["seo_title"]
        )

    if not result["og_description"]:

        result["og_description"] = (
            result["meta_description"]
        )

    # ========================================================
    # FALLBACK TWITTER
    # ========================================================

    if not result["twitter_title"]:

        result["twitter_title"] = (
            result["seo_title"]
        )

    if not result["twitter_description"]:

        result["twitter_description"] = (
            result["meta_description"]
        )

    # ========================================================
    # FALLBACK IMAGE ALT
    # ========================================================

    if not result["featured_image_alt"]:

        result["featured_image_alt"] = (
            result["focus_keyword"]
            or result["title"]
        )

    # ========================================================
    # CLEAN SEO FIELDS
    # ========================================================

    result["title"] = (
        result["title"]
        .strip()
    )

    result["slug"] = (
        result["slug"]
        .strip()
    )

    result["excerpt"] = (
        result["excerpt"]
        .strip()
    )

    result["content"] = (
        result["content"]
        .strip()
    )

    result["focus_keyword"] = (
        result["focus_keyword"]
        .strip()
    )

    result["search_intent"] = (
        result["search_intent"]
        .strip()
    )

    result["seo_title"] = _trim(
        result["seo_title"],
        70,
    )

    result["meta_description"] = _trim(
        result["meta_description"],
        320,
    )

    result["og_title"] = _trim(
        result["og_title"],
        70,
    )

    result["og_description"] = _trim(
        result["og_description"],
        320,
    )

    result["twitter_title"] = _trim(
        result["twitter_title"],
        70,
    )

    result["twitter_description"] = _trim(
        result["twitter_description"],
        320,
    )

    result["featured_image_alt"] = _trim(
        result["featured_image_alt"],
        255,
    )

    # ========================================================
    # REMOVE DUPLICATE SECONDARY KEYWORDS
    # ========================================================

    unique_keywords = []

    seen = set()

    for keyword in result["secondary_keywords"]:

        keyword = str(
            keyword
        ).strip()

        if not keyword:
            continue

        normalized = keyword.lower()

        if normalized in seen:
            continue

        seen.add(
            normalized,
        )

        unique_keywords.append(
            keyword,
        )

    result["secondary_keywords"] = (
        unique_keywords[:MAX_KEYWORDS]
    )

    # ========================================================
    # CLEAN OTHER LIST FIELDS
    # ========================================================

    result["image_captions"] = [
        str(item).strip()
        for item in result["image_captions"]
        if str(item).strip()
    ]

    result["faq"] = [
        item
        for item in result["faq"]
        if item
    ]

    result["internal_link_suggestions"] = [
        str(item).strip()
        for item in result["internal_link_suggestions"]
        if str(item).strip()
    ]

    result["related_product_suggestions"] = [
        str(item).strip()
        for item in result["related_product_suggestions"]
        if str(item).strip()
    ]

    # ========================================================
    # FINAL VALIDATION
    # ========================================================

    if not result["title"]:

        raise RuntimeError(
            "AI generated an article without a title."
        )

    if not result["content"]:

        raise RuntimeError(
            "AI generated an article without content."
        )

    if not result["focus_keyword"]:

        raise RuntimeError(
            "AI generated an article without a focus keyword."
        )

    # ========================================================
    # DEBUG
    # ========================================================

    print(
        "\n=================================================="
    )

    print(
        "BLOG AI GENERATION SUCCESS"
    )

    print(
        "=================================================="
    )

    print(
        "MODEL:",
        model,
    )

    print(
        "TITLE:",
        result["title"],
    )

    print(
        "FOCUS KEYWORD:",
        result["focus_keyword"],
    )

    print(
        "SEO TITLE:",
        result["seo_title"],
    )

    print(
        "META DESCRIPTION:",
        result["meta_description"],
    )

    print(
        "CONTENT LENGTH:",
        len(result["content"]),
    )

    print(
        "==================================================\n"
    )

    return result