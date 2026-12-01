from .models import CartItem
from django.db.models import Sum

def cart_count(request):
    count = 0

    if request.user.is_authenticated:
        result = CartItem.objects.filter(user=request.user).aggregate(
            total=Sum('quantity')
        )
        count = result['total'] or 0

    return {'cart_count': count}

from .models import Order

def active_orders(request):
    if request.user.is_authenticated:
        count = Order.objects.filter(
            user=request.user
        ).exclude(status__in=['Delivered', 'Cancelled']).count()
        return {'active_order_count': count}
    return {'active_order_count': 0}


from django.conf import settings

def google_settings(request):
    return {
        'GOOGLE_CLIENT_ID': settings.GOOGLE_CLIENT_ID
    }

from django.conf import settings
from django.db.models import Sum
from .models import CartItem, Order  # change to your real models

def global_context(request):
    ctx = {
        "cart_count": 0,
        "active_order_count": 0,
        "GOOGLE_CLIENT_ID": getattr(settings, "GOOGLE_CLIENT_ID", ""),
    }

    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        ctx["cart_count"] = (
            CartItem.objects.filter(user=user).aggregate(t=Sum("quantity"))["t"] or 0
        )
        ctx["active_order_count"] = (
            Order.objects.filter(user=user)
            .exclude(status__in=["delivered", "cancelled"])
            .count()
        )
    return ctx