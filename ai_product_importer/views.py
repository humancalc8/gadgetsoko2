import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from app.models import Product, ProductImage, Category, Brand
from .models import AIProductImport
from .services.import_pipeline import process_ai_product_import


def staff_required(view_func):
    return login_required(user_passes_test(
        lambda user: user.is_staff,
        login_url="/"
    )(view_func))


@staff_required
def ai_import_dashboard(request):
    imports = AIProductImport.objects.prefetch_related("images")[:30]

    counts = {
        "total": AIProductImport.objects.count(),
        "review": AIProductImport.objects.filter(status="review").count(),
        "published": AIProductImport.objects.filter(status="published").count(),
        "failed": AIProductImport.objects.filter(status="failed").count(),
    }

    return render(request, "ai_product_importer/dashboard.html", {
        "imports": imports,
        "counts": counts,
    })


@staff_required
def ai_import_create(request):
    if request.method == "POST":
        source_url = request.POST.get("source_url", "").strip()

        try:
            URLValidator(schemes=["http", "https"])(source_url)
        except ValidationError:
            messages.error(request, "Enter a valid product page URL.")
            return redirect("ai_import_create")

        record = AIProductImport.objects.create(
            source_url=source_url,
            created_by=request.user,
        )

        try:
            process_ai_product_import(record.pk)
        except Exception as exc:
            record.mark_failed(str(exc))

        return redirect("ai_import_detail", pk=record.pk)

    return render(request, "ai_product_importer/create.html")


@staff_required
def ai_import_detail(request, pk):
    record = get_object_or_404(
        AIProductImport.objects.prefetch_related("images"),
        pk=pk,
    )

    return render(request, "ai_product_importer/detail.html", {
        "record": record,
        "categories": Category.objects.order_by("name"),
        "brands": Brand.objects.order_by("name"),
    })


@staff_required
@require_POST
def ai_import_run(request, pk):
    record = get_object_or_404(AIProductImport, pk=pk)

    if record.status in ("published", "approved"):
        messages.warning(request, "This product has already been approved or published.")
        return redirect("ai_import_detail", pk=pk)

    process_ai_product_import(record.pk)

    record.refresh_from_db()

    if record.status == "review":
        messages.success(request, "Product extraction completed. Review the details and images.")
    else:
        messages.error(request, record.error_message or "The import could not be completed.")

    return redirect("ai_import_detail", pk=pk)


@staff_required
@require_POST
def ai_import_set_main_image(request, pk, image_id):
    record = get_object_or_404(AIProductImport, pk=pk)
    image = get_object_or_404(
        record.images,
        pk=image_id,
        status="downloaded",
    )

    record.images.update(is_main=False)
    image.is_main = True
    image.save(update_fields=["is_main"])

    messages.success(request, "Main product image updated.")
    return redirect("ai_import_detail", pk=pk)


@staff_required
@require_POST
def ai_import_approve(request, pk):
    record = get_object_or_404(AIProductImport, pk=pk)

    if record.status != "review":
        messages.error(request, "Only products ready for review can be approved.")
        return redirect("ai_import_detail", pk=pk)

    try:
        price = Decimal(request.POST.get("selling_price_kes", "").strip())
        if not price.is_finite() or price <= 0:
            raise InvalidOperation
    except (InvalidOperation, TypeError, ValueError):
        messages.error(request, "Enter a valid KSh selling price greater than zero.")
        return redirect("ai_import_detail", pk=pk)

    category = get_object_or_404(
        Category,
        pk=request.POST.get("selected_category"),
    )

    brand_id = request.POST.get("selected_brand")
    brand = Brand.objects.filter(pk=brand_id).first() if brand_id else None

    try:
        stock = int(request.POST.get("stock", "10"))
        if stock < 0:
            raise ValueError
    except (TypeError, ValueError):
        messages.error(request, "Enter a valid stock quantity.")
        return redirect("ai_import_detail", pk=pk)

    main_image_id = request.POST.get("main_image_id")
    if main_image_id:
        record.images.filter(status="downloaded").update(is_main=False)
        record.images.filter(
            pk=main_image_id,
            status="downloaded",
        ).update(is_main=True)

    elif not record.images.filter(status="downloaded", is_main=True).exists():
        first_image = record.images.filter(status="downloaded").first()
        if first_image:
            first_image.is_main = True
            first_image.save(update_fields=["is_main"])

    record.selling_price_kes = price
    record.selected_category = category
    record.selected_brand = brand
    record.stock = stock
    record.stock_confirmed = request.POST.get("stock_confirmed") == "on"
    record.status = "approved"
    record.save()

    messages.success(request, "Product approved. It is ready to publish.")
    return redirect("ai_import_detail", pk=pk)


def _unique_product_slug(name):
    base = slugify(name)[:180] or "product"
    candidate = base
    counter = 2

    while Product.objects.filter(slug=candidate).exists():
        suffix = f"-{counter}"
        candidate = f"{base[:180 - len(suffix)]}{suffix}"
        counter += 1

    return candidate


@staff_required
@require_POST
def ai_import_publish(request, pk):
    record = get_object_or_404(
        AIProductImport.objects.prefetch_related("images"),
        pk=pk,
    )

    if record.status != "approved":
        messages.error(request, "Approve the product before publishing it.")
        return redirect("ai_import_detail", pk=pk)

    if not record.selling_price_kes or not record.selected_category:
        messages.error(request, "A KSh selling price and category are required.")
        return redirect("ai_import_detail", pk=pk)

    if not record.stock_confirmed:
        messages.error(request, "Confirm the stock quantity before publishing.")
        return redirect("ai_import_detail", pk=pk)

    main_image = record.images.filter(
        status="downloaded",
        is_main=True,
    ).first()

    if not main_image:
        main_image = record.images.filter(status="downloaded").first()

    try:
        with transaction.atomic():
            product = Product.objects.create(
                name=record.title[:255],
                slug=_unique_product_slug(record.title),
                price=record.selling_price_kes,
                stock=record.stock,
                category=record.selected_category,
                brand=record.selected_brand,
                short_description=record.short_description[:300],
                detailed_description=record.detailed_description,
                specifications=json.dumps(
                    record.specifications or {},
                    ensure_ascii=False,
                    indent=2,
                ),
                product_details=record.product_details or {},
            )

            if main_image and main_image.image:
                main_image.image.open("rb")
                product.image.save(
                    main_image.image.name.split("/")[-1],
                    main_image.image.file,
                    save=True,
                )
                main_image.image.close()

            for imported_image in record.images.filter(
                status="downloaded"
            ).exclude(pk=main_image.pk if main_image else None):
                if not imported_image.image:
                    continue

                imported_image.image.open("rb")
                gallery_image = ProductImage(
                    product=product,
                    alt_text=imported_image.alt_text or record.title,
                )
                gallery_image.image.save(
                    imported_image.image.name.split("/")[-1],
                    imported_image.image.file,
                    save=True,
                )
                imported_image.image.close()

            record.product = product
            record.status = "published"
            record.save(update_fields=[
                "product",
                "status",
                "updated_at",
            ])

        messages.success(request, f"{product.name} has been published to the catalogue.")

    except Exception as exc:
        messages.error(request, f"Publishing failed: {exc}")

    return redirect("ai_import_detail", pk=pk)