
from urllib.parse import urlsplit
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.core.validators import URLValidator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from app.models import Category, Brand

from .models import ImportSource, ImportJob, ImportItem
from .services.catalogue_job import CatalogueJobService
from .services.item_processor import ProductItemProcessor
from .services.validator import ProductValidator
from .services.publishing_service import (
    ProductPublishingService,
    ProductPublishingError,
)


MAX_BULK_URLS = 15
MAX_PRODUCT_PRICE = Decimal("99999999.99")
MAX_STOCK = 2147483647


# =========================================================
# FORMS
# =========================================================

class ImportSourceForm(forms.ModelForm):

    class Meta:
        model = ImportSource
        fields = [
            "name",
            "base_url",
            "platform",
            "is_active",
            "access_notes",
        ]
        widgets = {
            "access_notes": forms.Textarea(attrs={"rows": 4}),
        }


class ImportItemReviewForm(forms.ModelForm):

    class Meta:
        model = ImportItem
        fields = [
            "title",
            "brand_name",
            "source_category",
            "price",
            "currency",
            "selling_price_kes",
            "short_description",
            "detailed_description",
            "specifications",
            "image_urls",
        ]
        widgets = {
            "price": forms.NumberInput(attrs={
                "step": "0.01",
                "readonly": True,
            }),
            "currency": forms.TextInput(attrs={
                "readonly": True,
            }),
            "selling_price_kes": forms.NumberInput(attrs={
                "step": "0.01",
                "min": "0.01",
                "placeholder": "Enter final selling price in KSh",
            }),
            "short_description": forms.Textarea(attrs={"rows": 3}),
            "detailed_description": forms.Textarea(attrs={"rows": 6}),
            "specifications": forms.Textarea(attrs={"rows": 6}),
            "image_urls": forms.Textarea(attrs={"rows": 5}),
        }


# =========================================================
# SHARED HELPERS
# =========================================================

def _normalise_urls(raw_urls):

    validator = URLValidator(schemes=["http", "https"])

    urls = []
    seen = set()

    for line in raw_urls.splitlines():

        url = line.strip()

        if not url or url in seen:
            continue

        validator(url)

        parsed = urlsplit(url)

        if not parsed.hostname or parsed.username or parsed.password:
            raise ValidationError(f"Invalid product URL: {url}")

        urls.append(url)
        seen.add(url)

    if not urls:
        raise ValidationError("Enter at least one product URL.")

    if len(urls) > MAX_BULK_URLS:
        raise ValidationError(
            f"You can submit a maximum of {MAX_BULK_URLS} URLs per batch."
        )

    return urls


def _source_matches_urls(source, urls):

    source_host = (urlsplit(source.base_url).hostname or "").lower()

    if not source_host:
        return False

    for url in urls:

        submitted_host = (urlsplit(url).hostname or "").lower()

        if not (
            submitted_host == source_host
            or submitted_host.endswith("." + source_host)
        ):
            return False

    return True


def _paginate(request, queryset, per_page=20):

    paginator = Paginator(queryset, per_page)
    return paginator.get_page(request.GET.get("page"))


def _batch_import_context(request, submitted_urls=""):

    return {
        "categories": Category.objects.all().order_by("name"),
        "brands": Brand.objects.all().order_by("name"),
        "sources": ImportSource.objects.filter(
            is_active=True
        ).order_by("name"),
        "submitted_urls": submitted_urls,
        "max_bulk_urls": MAX_BULK_URLS,
    }


def _validate_item_for_approval(item):

    validation = ProductValidator().validate(item)

    errors = list(validation.get("errors", []))

    # The supplier currency is not required to be KES.
    # The final KSh price is entered separately.

    return validation, errors


def _validate_kes_price(value):

    if value is None or isinstance(value, bool):
        raise ValueError("Enter a final selling price in KSh.")

    try:
        price = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Enter a valid KSh selling price.")

    if not price.is_finite():
        raise ValueError("The KSh selling price must be a finite number.")

    if price <= 0:
        raise ValueError("The KSh selling price must be greater than zero.")

    if price > MAX_PRODUCT_PRICE:
        raise ValueError("The KSh selling price exceeds the maximum allowed.")

    if price.as_tuple().exponent < -2:
        raise ValueError("The KSh selling price cannot have more than two decimal places.")

    return price


def _process_import_job(job):
    """
    Shared extraction logic for individual and bulk job processing.
    Uses the same services as the individual Run Import action.
    """

    if job.status not in (
        ImportJob.Status.PENDING,
        ImportJob.Status.QUEUED,
    ):
        raise ValueError(
            "Only pending or queued jobs can be processed."
        )

    if (
        job.scope == ImportJob.ImportScope.CATALOGUE
        and job.status == ImportJob.Status.PENDING
    ):
        CatalogueJobService().run(job)
        job.refresh_from_db()

    result = ProductItemProcessor().process_job(job)

    job.refresh_from_db()

    return result


# =========================================================
# IMPORTER OVERVIEW
# =========================================================

@staff_member_required
def importer_dashboard(request):

    context = {
        "total_jobs": ImportJob.objects.count(),

        "pending_jobs": ImportJob.objects.filter(
            status__in=[
                ImportJob.Status.PENDING,
                ImportJob.Status.QUEUED,
            ]
        ).count(),

        "running_jobs": ImportJob.objects.filter(
            status=ImportJob.Status.RUNNING
        ).count(),

        "total_sources": ImportSource.objects.count(),

        "active_sources": ImportSource.objects.filter(
            is_active=True
        ).count(),

        "total_items": ImportItem.objects.count(),

        "review_items": ImportItem.objects.filter(
            status__in=[
                ImportItem.Status.EXTRACTED,
                ImportItem.Status.NEEDS_REVIEW,
            ]
        ).count(),

        "approved_items": ImportItem.objects.filter(
            status=ImportItem.Status.APPROVED
        ).count(),

        "recent_jobs": ImportJob.objects.select_related(
            "source"
        ).order_by("-created_at")[:8],

        "recent_items": ImportItem.objects.select_related(
            "job"
        ).order_by("-created_at")[:8],
    }

    return render(
        request,
        "product_importer/dashboard.html",
        context,
    )


# =========================================================
# IMPORT JOBS
# =========================================================

@staff_member_required
def import_job_list(request):

    jobs = ImportJob.objects.select_related(
        "source",
        "selected_category",
        "selected_brand",
        "requested_by",
    ).order_by("-created_at")

    status = request.GET.get("status", "").strip()
    search = request.GET.get("q", "").strip()

    if status:
        jobs = jobs.filter(status=status)

    if search:

        search_filter = (
            Q(source_url__icontains=search)
            | Q(source__name__icontains=search)
            | Q(error_message__icontains=search)
        )

        if search.isdigit():
            search_filter |= Q(pk=int(search))

        jobs = jobs.filter(search_filter)

    context = {
        "jobs": _paginate(request, jobs),
        "selected_status": status,
        "search_query": search,
        "status_choices": ImportJob.Status.choices,
    }

    return render(
        request,
        "product_importer/job_list.html",
        context,
    )


@staff_member_required
def import_job_detail(request, job_id):

    job = get_object_or_404(
        ImportJob.objects.select_related(
            "source",
            "selected_category",
            "selected_brand",
            "requested_by",
        ),
        pk=job_id,
    )

    all_items = job.items.all()

    successful_items = all_items.filter(
        status__in=[
            ImportItem.Status.EXTRACTED,
            ImportItem.Status.NEEDS_REVIEW,
            ImportItem.Status.APPROVED,
            ImportItem.Status.IMPORTED,
        ]
    ).count()

    context = {
        "job": job,

        "items": _paginate(
            request,
            all_items.order_by("-created_at"),
            30,
        ),

        "item_count": all_items.count(),
        "successful_items": successful_items,

        "total_processed": all_items.exclude(
            status__in=[
                ImportItem.Status.DISCOVERED,
                ImportItem.Status.EXTRACTING,
            ]
        ).count(),

        "total_duplicates": all_items.filter(
            status=ImportItem.Status.DUPLICATE
        ).count(),

        "pending_review": all_items.filter(
            status__in=[
                ImportItem.Status.EXTRACTED,
                ImportItem.Status.NEEDS_REVIEW,
            ]
        ).count(),

        "approved_items": all_items.filter(
            status=ImportItem.Status.APPROVED
        ).count(),

        "published_items": all_items.filter(
            status=ImportItem.Status.IMPORTED
        ).count(),

        "failed_items": all_items.filter(
            status=ImportItem.Status.FAILED
        ).count(),

        "rejected_items": all_items.filter(
            status=ImportItem.Status.REJECTED
        ).count(),
    }

    return render(
        request,
        "product_importer/job_detail.html",
        context,
    )


@staff_member_required
@require_POST
def run_import_job(request, job_id):

    job = get_object_or_404(
        ImportJob.objects.select_related("source"),
        pk=job_id,
    )

    try:

        result = _process_import_job(job)

        messages.success(
            request,
            (
                f"Job #{job.pk} finished. "
                f"{result['successful']} products extracted; "
                f"{result['failed']} failed. "
                f"Status: {result['status']}."
            ),
        )

    except Exception as exc:

        job.refresh_from_db()

        job.error_message = str(exc)
        job.status = ImportJob.Status.FAILED

        job.save(update_fields=[
            "error_message",
            "status",
            "updated_at",
        ])

        messages.error(
            request,
            f"Job #{job.pk} could not be completed: {exc}",
        )

    return redirect("import_job_detail", job_id=job.pk)


# =========================================================
# BULK IMPORT JOB MANAGEMENT
# =========================================================

@staff_member_required
@require_POST
def bulk_manage_import_jobs(request):

    selected_ids = request.POST.getlist("job_ids")
    action = request.POST.get("action", "").strip()

    if not selected_ids:
        messages.error(request, "Select at least one import job.")
        return redirect("import_job_list")

    try:
        selected_ids = list(dict.fromkeys(
            int(job_id) for job_id in selected_ids
        ))
    except (TypeError, ValueError):
        messages.error(request, "Invalid job selection.")
        return redirect("import_job_list")

    jobs = ImportJob.objects.filter(
        pk__in=selected_ids
    ).select_related("source").order_by("pk")

    if not jobs.exists():
        messages.error(request, "No matching import jobs were found.")
        return redirect("import_job_list")

    selected_count = jobs.count()

    # -----------------------------------------------------
    # DELETE SELECTED JOBS
    # -----------------------------------------------------

    if action == "delete":

        protected_job_ids = set(
            ImportItem.objects.filter(
                job__in=jobs,
                product__isnull=False,
            ).values_list("job_id", flat=True)
        )

        deletable_jobs = jobs.exclude(
            pk__in=protected_job_ids
        )

        deletable_count = deletable_jobs.count()
        blocked_count = len(protected_job_ids)

        if deletable_count:
            deletable_jobs.delete()

            messages.success(
                request,
                f"{deletable_count} import jobs deleted.",
            )

        if blocked_count:
            messages.warning(
                request,
                (
                    f"{blocked_count} jobs were not deleted because "
                    "they contain products already linked to your store."
                ),
            )

        if not deletable_count and not blocked_count:
            messages.warning(request, "No jobs were deleted.")

        return redirect("import_job_list")

    # -----------------------------------------------------
    # RUN SELECTED JOBS
    # -----------------------------------------------------

    if action == "run":

        success_count = 0
        failure_count = 0
        errors = []

        for job in jobs:

            try:

                result = _process_import_job(job)
                success_count += 1

            except Exception as exc:

                failure_count += 1

                job.refresh_from_db()
                job.error_message = str(exc)
                job.status = ImportJob.Status.FAILED

                job.save(update_fields=[
                    "error_message",
                    "status",
                    "updated_at",
                ])

                if len(errors) < 10:
                    errors.append(f"Job #{job.pk}: {exc}")

        if success_count:
            messages.success(
                request,
                f"{success_count} of {selected_count} jobs processed successfully.",
            )

        if failure_count:
            messages.warning(
                request,
                f"{failure_count} jobs could not be processed.",
            )

            for error in errors:
                messages.error(request, error)

            if failure_count > len(errors):
                messages.warning(
                    request,
                    f"{failure_count - len(errors)} additional errors were not displayed.",
                )

        return redirect("import_job_list")

    # -----------------------------------------------------
    # PUBLISH APPROVED ITEMS FROM SELECTED JOBS
    # -----------------------------------------------------

    if action == "publish_fetched":

        selected_items = ImportItem.objects.filter(
            job__in=jobs
        ).select_related(
            "job",
            "product",
        )

        eligible_items = selected_items.filter(
            status=ImportItem.Status.APPROVED,
            product__isnull=True,
        )

        eligible_count = eligible_items.count()
        skipped_count = selected_items.count() - eligible_count

        if not eligible_count:

            messages.warning(
                request,
                (
                    "There are no approved, unpublished items in the "
                    "selected jobs. Review and approve extracted products first."
                ),
            )

            return redirect("import_job_list")

        service = ProductPublishingService()

        success_count = 0
        failure_count = 0
        errors = []

        try:

            for item in eligible_items.iterator():

                try:

                    with transaction.atomic():

                        item.refresh_from_db()

                        if (
                            item.status != ImportItem.Status.APPROVED
                            or item.product_id
                        ):
                            raise ValueError(
                                "Item is no longer eligible for publishing."
                            )

                        result = service.publish_item(
                            item,
                            allow_draft=True,
                        )

                        if not result.get("success"):

                            if result.get("duplicate"):
                                raise ValueError(
                                    "A duplicate product was detected."
                                )

                            raise ValueError(
                                result.get("message")
                                or "Publishing was unsuccessful."
                            )

                    success_count += 1

                except Exception as exc:

                    failure_count += 1

                    if len(errors) < 10:
                        errors.append(f"Item #{item.pk}: {exc}")

        finally:
            service.close()

        if success_count:
            messages.success(
                request,
                (
                    f"{success_count} products successfully published "
                    "to your Gadget Soko catalogue."
                ),
            )

        if skipped_count:
            messages.warning(
                request,
                (
                    f"{skipped_count} items were skipped because they "
                    "were not approved or were already linked to products."
                ),
            )

        if failure_count:
            messages.warning(
                request,
                f"{failure_count} approved items could not be published.",
            )

            for error in errors:
                messages.error(request, error)

            if failure_count > len(errors):
                messages.warning(
                    request,
                    f"{failure_count - len(errors)} additional errors were not displayed.",
                )

        return redirect("import_job_list")

    messages.error(request, "Choose a valid bulk job action.")
    return redirect("import_job_list")


# =========================================================
# BULK IMPORT
# EACH URL CREATES A SEPARATE INDIVIDUAL JOB
# =========================================================

@staff_member_required
def bulk_import_view(request):

    if request.method == "GET":
        return render(
            request,
            "product_importer/batch_import.html",
            _batch_import_context(request),
        )

    raw_urls = request.POST.get("product_urls", "")

    category_id = request.POST.get("category", "").strip()
    brand_id = request.POST.get("brand", "").strip()
    source_id = request.POST.get("source", "").strip()

    try:

        urls = _normalise_urls(raw_urls)

        if not category_id:
            raise ValidationError("Select a product category.")

        try:
            category = Category.objects.get(pk=category_id)
        except Category.DoesNotExist:
            raise ValidationError("The selected category does not exist.")

        brand = None

        if brand_id:
            try:
                brand = Brand.objects.get(pk=brand_id)
            except Brand.DoesNotExist:
                raise ValidationError("The selected brand does not exist.")

        source = None

        if source_id:

            try:
                source = ImportSource.objects.get(
                    pk=source_id,
                    is_active=True,
                )
            except ImportSource.DoesNotExist:
                raise ValidationError(
                    "The selected source is unavailable or inactive."
                )

            if not _source_matches_urls(source, urls):
                raise ValidationError(
                    "The selected import source does not match every "
                    "submitted URL. Choose Auto-detect or use URLs "
                    "from the selected source."
                )

        platform = (
            source.platform.strip().lower()
            if source and source.platform
            else "unknown"
        )

        created_jobs = []

        with transaction.atomic():

            for url in urls:

                job = ImportJob.objects.create(
                    source=source,
                    selected_category=category,
                    selected_brand=brand,
                    source_url=url,
                    scope=ImportJob.ImportScope.SINGLE,
                    publishing_mode=ImportJob.PublishingMode.DRAFT,
                    status=ImportJob.Status.PENDING,
                    source_platform=platform,
                    max_products=1,
                    use_ai=True,
                    total_discovered=1,
                    requested_by=request.user,
                )

                ImportItem.objects.create(
                    job=job,
                    product_url=url,
                    status=ImportItem.Status.DISCOVERED,
                )

                created_jobs.append(job)

        messages.success(
            request,
            (
                f"{len(created_jobs)} individual import jobs created. "
                "Each job contains one product URL and is awaiting extraction."
            ),
        )

        return redirect("import_job_list")

    except ValidationError as exc:

        messages.error(request, "; ".join(exc.messages))

    except Exception as exc:

        messages.error(
            request,
            f"The import jobs could not be created: {exc}",
        )

    return render(
        request,
        "product_importer/batch_import.html",
        _batch_import_context(request, submitted_urls=raw_urls),
    )


# =========================================================
# IMPORT SOURCES
# =========================================================

@staff_member_required
def import_source_list(request):

    sources = ImportSource.objects.all().order_by("-created_at")

    search = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()

    if search:
        sources = sources.filter(
            Q(name__icontains=search)
            | Q(base_url__icontains=search)
            | Q(platform__icontains=search)
        )

    if status == "active":
        sources = sources.filter(is_active=True)
    elif status == "inactive":
        sources = sources.filter(is_active=False)

    context = {
        "sources": _paginate(request, sources),
        "search_query": search,
        "selected_status": status,
    }

    return render(
        request,
        "product_importer/source_list.html",
        context,
    )


@staff_member_required
def import_source_create(request):

    form = ImportSourceForm(request.POST or None)

    if request.method == "POST" and form.is_valid():

        source = form.save()

        messages.success(
            request,
            f"Import source '{source.name}' has been created.",
        )

        return redirect("import_source_list")

    return render(
        request,
        "product_importer/source_form.html",
        {
            "form": form,
            "page_title": "Add Import Source",
        },
    )


@staff_member_required
def import_source_edit(request, source_id):

    source = get_object_or_404(ImportSource, pk=source_id)

    form = ImportSourceForm(
        request.POST or None,
        instance=source,
    )

    if request.method == "POST" and form.is_valid():

        form.save()

        messages.success(request, "Import source updated.")

        return redirect("import_source_list")

    return render(
        request,
        "product_importer/source_form.html",
        {
            "form": form,
            "source": source,
            "page_title": "Edit Import Source",
        },
    )


@staff_member_required
@require_POST
def import_source_toggle(request, source_id):

    source = get_object_or_404(ImportSource, pk=source_id)

    source.is_active = not source.is_active

    source.save(update_fields=[
        "is_active",
        "updated_at",
    ])

    messages.success(
        request,
        (
            f"{source.name} is now "
            f"{'active' if source.is_active else 'inactive'}."
        ),
    )

    return redirect("import_source_list")


# =========================================================
# IMPORT ITEMS / PRODUCT REVIEW
# =========================================================

@staff_member_required
def import_item_list(request):

    items = ImportItem.objects.select_related(
        "job",
        "product",
        "duplicate_product",
        "selected_brand",
        "selected_category",
    ).order_by("-created_at")

    status = request.GET.get("status", "").strip()
    search = request.GET.get("q", "").strip()

    if status:
        items = items.filter(status=status)

    if search:

        search_filter = (
            Q(title__icontains=search)
            | Q(brand_name__icontains=search)
            | Q(external_id__icontains=search)
            | Q(product_url__icontains=search)
        )

        if search.isdigit():
            search_filter |= Q(pk=int(search))

        items = items.filter(search_filter)

    context = {
        "items": _paginate(request, items),
        "selected_status": status,
        "search_query": search,
        "status_choices": ImportItem.Status.choices,

        "brands": Brand.objects.all().order_by("name"),
        "categories": Category.objects.all().order_by("name"),

        "approved_count": ImportItem.objects.filter(
            status=ImportItem.Status.APPROVED,
            product__isnull=True,
        ).count(),

        "review_count": ImportItem.objects.filter(
            status__in=[
                ImportItem.Status.EXTRACTED,
                ImportItem.Status.NEEDS_REVIEW,
            ]
        ).count(),

        "published_count": ImportItem.objects.filter(
            status=ImportItem.Status.IMPORTED
        ).count(),
    }

    return render(
        request,
        "product_importer/item_list.html",
        context,
    )


@staff_member_required
def import_item_detail(request, item_id):

    item = get_object_or_404(
        ImportItem.objects.select_related(
            "job",
            "product",
            "duplicate_product",
            "selected_brand",
            "selected_category",
        ),
        pk=item_id,
    )

    form = ImportItemReviewForm(
        request.POST or None,
        instance=item,
    )

    if request.method == "POST":

        if item.status in (
            ImportItem.Status.IMPORTED,
            ImportItem.Status.REJECTED,
        ):
            messages.error(
                request,
                "This item can no longer be edited.",
            )

            return redirect("import_item_detail", item_id=item.pk)

        if form.is_valid():

            form.save()

            messages.success(
                request,
                "Product information and KSh selling price updated.",
            )

            return redirect("import_item_detail", item_id=item.pk)

    return render(
        request,
        "product_importer/item_detail.html",
        {
            "item": item,
            "form": form,
        },
    )


@staff_member_required
@require_POST
def mark_item_for_review(request, item_id):

    item = get_object_or_404(ImportItem, pk=item_id)

    if item.status not in (
        ImportItem.Status.DISCOVERED,
        ImportItem.Status.EXTRACTED,
    ):
        messages.error(
            request,
            "Only discovered or extracted items can be marked for review.",
        )

    else:

        item.status = ImportItem.Status.NEEDS_REVIEW

        item.save(update_fields=[
            "status",
            "updated_at",
        ])

        messages.success(request, "Item marked for review.")

    return redirect("import_item_detail", item_id=item.pk)


# =========================================================
# APPROVE IMPORT ITEM
# =========================================================

@staff_member_required
@require_POST
def approve_import_item(request, item_id):

    item = get_object_or_404(
        ImportItem.objects.select_related("job"),
        pk=item_id,
    )

    if item.status not in (
        ImportItem.Status.NEEDS_REVIEW,
        ImportItem.Status.EXTRACTED,
    ):
        messages.error(
            request,
            "Only extracted items awaiting review can be approved.",
        )

        return redirect("import_item_detail", item_id=item.pk)

    try:

        validation, errors = _validate_item_for_approval(item)

        if errors:

            item.validation_errors = errors
            item.error_message = "Approval failed: " + "; ".join(errors)

            item.save(update_fields=[
                "validation_errors",
                "error_message",
                "updated_at",
            ])

            messages.error(
                request,
                "This product did not pass validation. Review the errors.",
            )

        else:

            cleaned_data = item.cleaned_data or {}

            if not isinstance(cleaned_data, dict):
                cleaned_data = {}

            item.validation_errors = []
            item.error_message = ""

            item.cleaned_data = {
                **cleaned_data,
                **validation.get("cleaned_data", {}),
            }

            item.status = ImportItem.Status.APPROVED

            item.save(update_fields=[
                "validation_errors",
                "error_message",
                "cleaned_data",
                "status",
                "updated_at",
            ])

            messages.success(
                request,
                "Product approved. It is ready for publishing.",
            )

    except Exception as exc:

        messages.error(
            request,
            f"Validation could not be completed: {exc}",
        )

    return redirect("import_item_detail", item_id=item.pk)


# =========================================================
# PUBLISH IMPORT ITEM
# =========================================================

@staff_member_required
@require_POST
def publish_import_item(request, item_id):

    item = get_object_or_404(
        ImportItem.objects.select_related("job"),
        pk=item_id,
    )

    if (
        item.status != ImportItem.Status.APPROVED
        or item.product_id
    ):
        messages.error(
            request,
            "Only approved products that have not already been imported can be published.",
        )

        return redirect("import_item_detail", item_id=item.pk)

    service = ProductPublishingService()

    try:

        result = service.publish_item(
            item,
            allow_draft=True,
        )

        if result.get("success"):

            messages.success(
                request,
                "Product successfully added to your store.",
            )

        elif result.get("duplicate"):

            messages.warning(
                request,
                "A duplicate product was detected. No new product was created.",
            )

        else:

            messages.error(
                request,
                result.get("message")
                or "The product could not be published.",
            )

    except ProductPublishingError as exc:

        messages.error(request, str(exc))

    except Exception as exc:

        messages.error(
            request,
            f"Publishing failed: {exc}",
        )

    finally:
        service.close()

    item.refresh_from_db()

    return redirect("import_item_detail", item_id=item.pk)


# =========================================================
# REJECT IMPORT ITEM
# =========================================================

@staff_member_required
@require_POST
def reject_import_item(request, item_id):

    item = get_object_or_404(ImportItem, pk=item_id)

    if item.status == ImportItem.Status.IMPORTED:

        messages.error(
            request,
            "An imported product cannot be rejected from this workflow.",
        )

    else:

        item.status = ImportItem.Status.REJECTED

        item.save(update_fields=[
            "status",
            "updated_at",
        ])

        messages.warning(request, "Product rejected.")

    return redirect("import_item_detail", item_id=item.pk)


# =========================================================
# BULK IMPORT ITEM MANAGEMENT
# =========================================================

@staff_member_required
@require_POST
def bulk_manage_import_items(request):

    selected_ids = request.POST.getlist("selected_items")
    action = request.POST.get("bulk_action", "").strip()

    if not selected_ids:
        messages.error(request, "Select at least one product.")
        return redirect("import_item_list")

    try:
        selected_ids = list(dict.fromkeys(
            int(item_id) for item_id in selected_ids
        ))
    except (TypeError, ValueError):
        messages.error(request, "Invalid product selection.")
        return redirect("import_item_list")

    items = ImportItem.objects.filter(
        pk__in=selected_ids
    ).select_related(
        "job",
        "product",
        "selected_brand",
        "selected_category",
    )

    if not items.exists():
        messages.error(request, "No matching import items were found.")
        return redirect("import_item_list")

    selected_count = items.count()

    success_count = 0
    failure_count = 0
    errors = []

    brand = None
    category = None
    amount = None

    # -----------------------------------------------------
    # VALIDATE ACTION AND INPUTS
    # -----------------------------------------------------

    try:

        if action == "set_brand":

            brand_id = request.POST.get("brand_id", "").strip()

            if not brand_id:
                raise ValueError("Select a brand.")

            brand = Brand.objects.get(pk=brand_id)

        elif action == "set_category":

            category_id = request.POST.get("category_id", "").strip()

            if not category_id:
                raise ValueError("Select a category.")

            category = Category.objects.get(pk=category_id)

        elif action in (
            "set_price",
            "adjust_price_fixed",
            "adjust_price_percent",
            "set_stock",
            "adjust_stock",
        ):

            raw_value = request.POST.get("bulk_value", "").strip()

            try:
                amount = Decimal(raw_value)
            except (InvalidOperation, TypeError, ValueError):
                raise ValueError("Enter a valid number.")

            if not amount.is_finite():
                raise ValueError("Enter a finite number.")

            if action == "set_price" and amount <= 0:
                raise ValueError("The KSh selling price must be greater than zero.")

            if action == "set_stock" and amount < 0:
                raise ValueError("Stock cannot be negative.")

            if action in (
                "set_price",
                "adjust_price_fixed",
                "adjust_price_percent",
            ):

                if abs(amount) > MAX_PRODUCT_PRICE:
                    raise ValueError("The price adjustment is too large.")

                if amount.as_tuple().exponent < -2:
                    raise ValueError(
                        "Prices can have a maximum of two decimal places."
                    )

            if action in ("set_stock", "adjust_stock"):

                if amount != amount.to_integral_value():
                    raise ValueError("Stock must be a whole number.")

                if abs(amount) > MAX_STOCK:
                    raise ValueError("The stock adjustment is too large.")

        elif action not in (
            "clear_brand",
            "approve",
            "reject",
            "publish",
            "delete",
        ):
            raise ValueError("Choose a valid bulk action.")

    except (
        ValueError,
        InvalidOperation,
        Brand.DoesNotExist,
        Category.DoesNotExist,
    ):

        messages.error(
            request,
            "Invalid bulk operation or value. Check your selections.",
        )

        return redirect("import_item_list")

    # -----------------------------------------------------
    # DELETE ONLY UNPUBLISHED IMPORT RECORDS
    # -----------------------------------------------------

    if action == "delete":

        deletable = items.filter(product__isnull=True)

        deleted_count = deletable.count()
        blocked_count = selected_count - deleted_count

        deletable.delete()

        if deleted_count:
            messages.success(
                request,
                f"{deleted_count} unpublished import items deleted.",
            )

        if blocked_count:
            messages.warning(
                request,
                (
                    f"{blocked_count} items were not deleted because "
                    "they are already linked to store products."
                ),
            )

        return redirect("import_item_list")

    publishing_service = None

    if action == "publish":
        publishing_service = ProductPublishingService()

    try:

        for item in items.iterator():

            try:

                with transaction.atomic():

                    # -------------------------------------
                    # SET BRAND
                    # -------------------------------------

                    if action == "set_brand":

                        item.selected_brand = brand
                        item.brand_was_cleared = False
                        item.brand_name = brand.name

                        item.save(update_fields=[
                            "selected_brand",
                            "brand_was_cleared",
                            "brand_name",
                            "updated_at",
                        ])

                        if item.product_id:
                            item.product.brand = brand
                            item.product.save(update_fields=["brand"])

                    # -------------------------------------
                    # CLEAR BRAND
                    # -------------------------------------

                    elif action == "clear_brand":

                        item.selected_brand = None
                        item.brand_was_cleared = True
                        item.brand_name = ""

                        item.save(update_fields=[
                            "selected_brand",
                            "brand_was_cleared",
                            "brand_name",
                            "updated_at",
                        ])

                        if item.product_id:
                            item.product.brand = None
                            item.product.save(update_fields=["brand"])

                    # -------------------------------------
                    # SET CATEGORY
                    # -------------------------------------

                    elif action == "set_category":

                        item.selected_category = category
                        item.source_category = category.name

                        item.save(update_fields=[
                            "selected_category",
                            "source_category",
                            "updated_at",
                        ])

                        if item.product_id:
                            item.product.category = category
                            item.product.save(update_fields=["category"])

                    # -------------------------------------
                    # KSH SELLING PRICE MANAGEMENT
                    # -------------------------------------

                    elif action in (
                        "set_price",
                        "adjust_price_fixed",
                        "adjust_price_percent",
                    ):

                        current_price = item.selling_price_kes

                        if action == "set_price":
                            new_price = amount

                        else:

                            if current_price is None:
                                raise ValueError(
                                    "This item has no KSh selling price. "
                                    "Set its selling price before applying adjustments."
                                )

                            if action == "adjust_price_fixed":
                                new_price = current_price + amount

                            else:
                                new_price = current_price * (
                                    Decimal("1") + amount / Decimal("100")
                                )

                        new_price = new_price.quantize(Decimal("0.01"))

                        new_price = _validate_kes_price(new_price)

                        item.selling_price_kes = new_price

                        item.save(update_fields=[
                            "selling_price_kes",
                            "updated_at",
                        ])

                        # Only update the store product price if
                        # the import item is already published.
                        if item.product_id:
                            item.product.price = new_price
                            item.product.save(update_fields=["price"])

                    # -------------------------------------
                    # STOCK MANAGEMENT
                    # -------------------------------------

                    elif action in ("set_stock", "adjust_stock"):

                        cleaned_data = item.cleaned_data or {}

                        if not isinstance(cleaned_data, dict):
                            cleaned_data = {}

                        if item.product_id:
                            current_stock = item.product.stock
                        else:
                            current_stock = cleaned_data.get("stock")

                        if current_stock is None:
                            raise ValueError(
                                "The current stock quantity has not been confirmed."
                            )

                        try:
                            current_stock = int(current_stock)
                        except (TypeError, ValueError):
                            raise ValueError(
                                "The current stock quantity is invalid."
                            )

                        if action == "set_stock":
                            new_stock = int(amount)
                        else:
                            new_stock = current_stock + int(amount)

                        if not 0 <= new_stock <= MAX_STOCK:
                            raise ValueError(
                                "The resulting stock quantity is invalid."
                            )

                        cleaned_data["stock"] = new_stock
                        item.cleaned_data = cleaned_data

                        item.save(update_fields=[
                            "cleaned_data",
                            "updated_at",
                        ])

                        if item.product_id:
                            item.product.stock = new_stock
                            item.product.save(update_fields=["stock"])

                    # -------------------------------------
                    # APPROVE
                    # -------------------------------------

                    elif action == "approve":

                        if item.status not in (
                            ImportItem.Status.EXTRACTED,
                            ImportItem.Status.NEEDS_REVIEW,
                        ):
                            raise ValueError(
                                "Only extracted items awaiting review can be approved."
                            )

                        validation, validation_errors = (
                            _validate_item_for_approval(item)
                        )

                        if validation_errors:
                            raise ValueError("; ".join(validation_errors))

                        cleaned_data = item.cleaned_data or {}

                        if not isinstance(cleaned_data, dict):
                            cleaned_data = {}

                        item.validation_errors = []
                        item.error_message = ""

                        item.cleaned_data = {
                            **cleaned_data,
                            **validation.get("cleaned_data", {}),
                        }

                        item.status = ImportItem.Status.APPROVED

                        item.save(update_fields=[
                            "validation_errors",
                            "error_message",
                            "cleaned_data",
                            "status",
                            "updated_at",
                        ])

                    # -------------------------------------
                    # REJECT
                    # -------------------------------------

                    elif action == "reject":

                        if item.status == ImportItem.Status.IMPORTED:
                            raise ValueError(
                                "Already published products cannot be rejected."
                            )

                        item.status = ImportItem.Status.REJECTED

                        item.save(update_fields=[
                            "status",
                            "updated_at",
                        ])

                    # -------------------------------------
                    # PUBLISH
                    # -------------------------------------

                    elif action == "publish":

                        if (
                            item.status != ImportItem.Status.APPROVED
                            or item.product_id
                        ):
                            raise ValueError(
                                "Only approved, unpublished items can be published."
                            )

                        result = publishing_service.publish_item(
                            item,
                            allow_draft=True,
                        )

                        if not result.get("success"):

                            raise ValueError(
                                result.get("message")
                                or "Publishing was unsuccessful."
                            )

                success_count += 1

            except Exception as exc:

                failure_count += 1

                if len(errors) < 10:
                    errors.append(f"Item #{item.pk}: {str(exc)}")

    finally:

        if publishing_service:
            publishing_service.close()

    if success_count:
        messages.success(
            request,
            (
                f"{success_count} of {selected_count} selected "
                "items processed successfully."
            ),
        )

    if failure_count:

        messages.warning(
            request,
            f"{failure_count} items could not be processed.",
        )

        for error in errors:
            messages.error(request, error)

        if failure_count > len(errors):
            messages.warning(
                request,
                (
                    f"{failure_count - len(errors)} additional errors "
                    "were not displayed."
                ),
            )

    return redirect("import_item_list")
