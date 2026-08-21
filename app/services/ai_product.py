# app/services/ai_product.py

import json
import logging
import os
import re

from google import genai

logger = logging.getLogger(__name__)


DEFAULT_GEMINI_MODEL = "gemini-3.6-flash"


def _get_gemini_model():
    return (
        os.getenv(
            "GEMINI_MODEL",
            DEFAULT_GEMINI_MODEL
        )
        .strip()
    )


def _extract_json(text):
    """
    Extract JSON even if Gemini wraps it in markdown.
    """

    if not text:
        raise ValueError(
            "Gemini returned an empty response."
        )

    text = text.strip()

    # Remove markdown code fences
    text = re.sub(
        r"^```(?:json)?\s*",
        "",
        text,
        flags=re.IGNORECASE
    )

    text = re.sub(
        r"\s*```$",
        "",
        text
    )

    text = text.strip()

    # Try direct JSON
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Try extracting JSON object
    start = text.find("{")
    end = text.rfind("}")

    if start != -1 and end != -1 and end > start:

        candidate = text[start:end + 1]

        try:
            return json.loads(candidate)

        except json.JSONDecodeError as exc:

            raise ValueError(
                "Gemini returned invalid JSON."
            ) from exc

    raise ValueError(
        "Gemini did not return valid product JSON."
    )


def generate_product_content(prompt):
    """
    Generate complete e-commerce product content
    using Gemini.
    """

    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise ValueError(
            "GEMINI_API_KEY is not configured."
        )

    try:

        client = genai.Client(
            api_key=api_key
        )

        model = _get_gemini_model()

        system_instruction = """
You are an expert Kenyan e-commerce product content writer,
SEO specialist and product merchandising assistant.

Generate accurate, useful and commercially strong product
content from the information supplied by the user.

Do not invent exact technical specifications that were not
provided. If information is unavailable, phrase the content
carefully rather than pretending it is confirmed.

Return ONLY valid JSON.

The JSON must contain exactly these fields:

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
    "seo_recommendations": "",

    "image_prompt": "",
    "video_prompt": ""
}

Requirements:

- name: clear product name
- short_description: concise e-commerce description
- detailed_description: detailed HTML-friendly product description
- specifications: readable specification information
- features: product features
- benefits: customer benefits
- seo_title: SEO-friendly title
- meta_description: compelling meta description
- focus_keyword: one primary keyword
- secondary_keywords: comma-separated keywords
- search_phrases: comma-separated search phrases
- slug: lowercase URL slug
- image_alt_text: descriptive image alt text
- faq: useful product FAQs
- buying_guide: helpful buying advice
- seo_recommendations: SEO improvement suggestions
- image_prompt: professional commercial product photography prompt
- video_prompt: product promotional video prompt

Optimize naturally for Kenyan buyers and Kenyan search intent
where appropriate.

Do not include markdown outside the JSON.
"""

        response = client.models.generate_content(
            model=model,
            contents=(
                system_instruction
                + "\n\nUSER PRODUCT INFORMATION:\n"
                + prompt
            ),
        )

        text = getattr(
            response,
            "text",
            None
        )

        if not text:
            raise ValueError(
                "Gemini returned no product content."
            )

        result = _extract_json(text)

        if not isinstance(result, dict):
            raise ValueError(
                "Gemini returned invalid product data."
            )

        return result

    except ValueError:
        raise

    except Exception as exc:

        logger.exception(
            "Gemini product generation failed."
        )

        error_text = str(exc)

        if "404" in error_text:

            raise ValueError(
                "Gemini model is unavailable. "
                "Check GEMINI_MODEL configuration."
            ) from exc

        if "401" in error_text or "API key" in error_text:

            raise ValueError(
                "Gemini authentication failed. "
                "Check GEMINI_API_KEY."
            ) from exc

        raise ValueError(
            "Gemini product generation failed."
        ) from exc