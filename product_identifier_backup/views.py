import json

from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from .services import (
    local_product_search,
    external_product_search,
    groq_research_candidate,
)


def staff_required(view):
    return login_required(user_passes_test(lambda u: u.is_staff, login_url="/")(view))


@staff_required
def finder_page(request):
    return render(request, "product_identifier/finder.html")


@staff_required
@require_POST
def finder_search(request):
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "error": "Invalid request data."}, status=400)

    query = str(payload.get("query", "")).strip()
    research = bool(payload.get("research", True))
    if not query:
        return JsonResponse({"ok": False, "error": "Scan a code or enter a model/barcode."}, status=400)
    if len(query) > 500:
        return JsonResponse({"ok": False, "error": "Identifier is too long."}, status=400)

    local_matches = local_product_search(query)
    exact_match = any(item["exact_match"] for item in local_matches)
    response = {
        "ok": True,
        "query": query,
        "matches": local_matches,
        "exact_match": exact_match,
        "external_results": [],
        "external_errors": [],
        "research": "",
        "research_error": "",
    }

    # Avoid external calls for exact local identifier matches.
    if not exact_match:
        try:
            external = external_product_search(query)
            response["external_results"] = external.get("results", [])
            response["external_errors"] = external.get("errors", [])
        except Exception as exc:
            response["external_errors"].append(str(exc)[:300])

    # Groq is the last fallback, not the primary barcode database or image downloader.
    if not exact_match and not response["external_results"] and research:
        groq_result = groq_research_candidate(query)
        response["research"] = (groq_result.get("research") or {}).get("text", "")
        response["research_error"] = (groq_result.get("research") or {}).get("error", "")
        if groq_result.get("candidate"):
            response["external_results"].append(groq_result["candidate"])

    return JsonResponse(response)
