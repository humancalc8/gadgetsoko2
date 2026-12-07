
from django.urls import path

from app import views
from .views import customer_detail, send_customer_email
from product_importer import views as importer_views


urlpatterns = [

    # =========================================================
    # HOMEPAGE
    # =========================================================

    path('', views.index_view, name='index'),
    path('index/', views.index_view, name='index'),


    # =========================================================
    # PRODUCTS
    # =========================================================

    path('products/', views.products_view, name='products'),
    path(
        'category/<int:category_id>/',
        views.products_view,
        name='products_by_category',
    ),
    path(
        'products/<int:pk>/',
        views.product_detail,
        name='product_detail',
    ),
    path(
        'brand/<int:brand_id>/',
        views.products_by_brand,
        name='products_by_brand',
    ),
    path('products/save/', views.save_product_ajax, name='save_product_ajax'),
    path('live-search/', views.live_search, name='live_search'),
    path('search/', views.search_view, name='search'),

    # Product AI generation
    path(
        'dashboard/products/generate-ai/',
        views.generate_product_ai,
        name='generate_product_ai',
    ),

    # Product SEO
    path(
        'dashboard/seo/live/',
        views.dashboard_live_seo_score,
        name='dashboard_live_seo_score',
    ),
    path(
        'dashboard/seo/generate/',
        views.dashboard_generate_product_seo,
        name='dashboard_generate_product_seo',
    ),


    # =========================================================
    # CART AND CHECKOUT
    # =========================================================

    path('cart/', views.view_cart, name='view_cart'),
    path(
        'add-to-cart/<int:product_id>/',
        views.add_to_cart,
        name='add_to_cart',
    ),
    path(
        'update-cart/<int:product_id>/',
        views.update_cart,
        name='update_cart',
    ),
    path(
        'remove-from-cart/<int:product_id>/',
        views.remove_from_cart,
        name='remove_from_cart',
    ),
    path(
        'increase-cart/<int:item_id>/',
        views.increase_cart,
        name='increase_cart',
    ),
    path(
        'decrease-cart/<int:item_id>/',
        views.decrease_cart,
        name='decrease_cart',
    ),
    path(
        'remove-cart/<int:item_id>/',
        views.remove_cart,
        name='remove_cart',
    ),
    path(
        'checkout/direct/<int:product_id>/',
        views.direct_checkout,
        name='direct_checkout',
    ),


    # =========================================================
    # PUBLIC PAGES
    # =========================================================

    path('about/', views.about, name='about'),
    path('check/', views.check, name='check'),
    path(
        'payment-instructions/<int:order_id>/',
        views.payment_instructions,
        name='payment_instructions',
    ),


    # =========================================================
    # USER AUTHENTICATION
    # =========================================================

    path('userlog/', views.userlog_view, name='userlog'),
    path('usersignup/', views.usersignup_view, name='usersignup'),
    path('signup/', views.usersignup_view, name='signup'),
    path('secretkey/', views.secretkey_view, name='secretkey'),
    path('logout/', views.logout_view, name='logout'),
    path(
        'change-password/',
        views.change_password_view,
        name='change_password',
    ),
    path('add_admin/', views.add_admin_view, name='add_admin_view'),
    path(
        'verify-signup-otp/',
        views.verify_signup_otp,
        name='verify_signup_otp',
    ),
    path(
        'accounts/google/onetap/',
        views.google_onetap_callback,
        name='google_onetap',
    ),
    path('profile/edit/', views.edit_profile, name='edit_profile'),
    path(
        'profile/check-username/',
        views.check_username,
        name='check_username',
    ),


    # =========================================================
    # CUSTOMER ORDERS
    # =========================================================

    path('my-orders/', views.my_orders, name='my_orders'),
    path(
        'cancel-order/<int:order_id>/',
        views.cancel_order,
        name='cancel_order',
    ),
    path(
        'receipt/download/<int:order_id>/',
        views.download_receipt,
        name='download_receipt',
    ),


    # =========================================================
    # ADMIN DASHBOARD
    # =========================================================

    path('dashboard/', views.dashboard_view, name='dashboard'),
    path('activity/', views.activity_view, name='activity'),
    path('analytics/', views.analytics_view, name='analytics'),
    path('settings/', views.settings_view, name='settings'),
    path('add_product/', views.add_product, name='add_product'),
    path('manage_products/', views.manage_products, name='manage_products'),
    path('manage_orders/', views.manage_orders, name='manage_orders'),
    path('customers/', views.customers, name='customers'),

    path(
        'dashboard/delete-orders/',
        views.delete_orders,
        name='delete_orders',
    ),
    path(
        'dashboard/delete-logs/',
        views.delete_logs,
        name='delete_logs',
    ),
    path(
        'bulk-delete/',
        views.bulk_delete_products,
        name='bulk_delete_products',
    ),
    path(
        'bulk-delete-orders/',
        views.bulk_delete_orders,
        name='bulk_delete_orders',
    ),
    path(
        'admin-panel/market-product/',
        views.market_product,
        name='market_product',
    ),

    # Order management
    path(
        'update_order_status/<int:order_id>/',
        views.update_order_status,
        name='update_order_status',
    ),
    path(
        'update-price/<int:pk>/',
        views.update_price,
        name='update_price',
    ),
    path(
        'mark-out-of-stock/<int:pk>/',
        views.mark_out_of_stock,
        name='mark_out_of_stock',
    ),

    # M-Pesa
    path('payment_callback/', views.mpesa_callback, name='mpesa_callback'),
    path(
        'mpesa/register/',
        views.register_mpesa_urls,
        name='register_mpesa_urls',
    ),


    # =========================================================
    # CUSTOM PRODUCT IMPORTER DASHBOARD
    # =========================================================

    path(
        'dashboard/product-importer/',
        importer_views.importer_dashboard,
        name='importer_dashboard',
    ),

    # Create import batch
    path(
        'dashboard/product-importer/bulk/',
        importer_views.bulk_import_view,
        name='bulk_product_import',
    ),

    # Import jobs
    path(
        'dashboard/product-importer/jobs/',
        importer_views.import_job_list,
        name='import_job_list',
    ),
    path(
        'dashboard/product-importer/jobs/<int:job_id>/',
        importer_views.import_job_detail,
        name='import_job_detail',
    ),

    # Run an individual import job
    path(
        'dashboard/product-importer/jobs/<int:job_id>/run/',
        importer_views.run_import_job,
        name='run_import_job',
    ),

    # Import sources
    path(
        'dashboard/product-importer/sources/',
        importer_views.import_source_list,
        name='import_source_list',
    ),
    path(
        'dashboard/product-importer/sources/add/',
        importer_views.import_source_create,
        name='import_source_create',
    ),
    path(
        'dashboard/product-importer/sources/<int:source_id>/edit/',
        importer_views.import_source_edit,
        name='import_source_edit',
    ),
    path(
        'dashboard/product-importer/sources/<int:source_id>/toggle/',
        importer_views.import_source_toggle,
        name='import_source_toggle',
    ),

    # Imported products and review
    path(
        'dashboard/product-importer/items/',
        importer_views.import_item_list,
        name='import_item_list',
    ),

    # Bulk item management
    path(
        'dashboard/product-importer/items/bulk/',
        importer_views.bulk_manage_import_items,
        name='bulk_manage_import_items',
    ),

    path(
        'dashboard/product-importer/items/<int:item_id>/',
        importer_views.import_item_detail,
        name='import_item_detail',
    ),
    path(
        'dashboard/product-importer/items/<int:item_id>/mark-review/',
        importer_views.mark_item_for_review,
        name='mark_item_for_review',
    ),
    path(
        'dashboard/product-importer/items/<int:item_id>/approve/',
        importer_views.approve_import_item,
        name='approve_import_item',
    ),
    path(
        'dashboard/product-importer/items/<int:item_id>/publish/',
        importer_views.publish_import_item,
        name='publish_import_item',
    ),
    path(
        'dashboard/product-importer/items/<int:item_id>/reject/',
        importer_views.reject_import_item,
        name='reject_import_item',
    ),


    # =========================================================
    # PUBLIC BLOG
    # =========================================================

    path('blog/', views.blog_list, name='blog_list'),
    path('blog/<slug:slug>/', views.blog_detail, name='blog_detail'),


    # =========================================================
    # DASHBOARD BLOG
    # =========================================================

    path('dashboard/blog/', views.dashboard_blog, name='dashboard_blog'),
    path(
        'dashboard/blog/add/',
        views.dashboard_add_blog,
        name='dashboard_add_blog',
    ),
    path(
        'dashboard/blog/generate-ai/',
        views.generate_blog_ai,
        name='generate_blog_ai',
    ),
    path(
        'dashboard/blog/<int:pk>/edit/',
        views.dashboard_blog_edit,
        name='dashboard_blog_edit',
    ),
    path('dashboard/blog/save/', views.save_blog, name='save_blog'),


    # =========================================================
    # AI IMAGE AND VIDEO GENERATION
    # =========================================================

    path(
        'dashboard/ai/generate-image/',
        views.generate_ai_image,
        name='generate_ai_image',
    ),
    path(
        'dashboard/ai/generate-video/',
        views.generate_ai_video,
        name='generate_ai_video',
    ),


    # =========================================================
    # AI CHAT
    # =========================================================

    path('sokobot-chat/', views.sokobot_chat, name='sokobot_chat'),


    # =========================================================
    # CUSTOMER MANAGEMENT
    # =========================================================

    path(
        'dashboard/customers/<int:pk>/',
        customer_detail,
        name='customer_detail',
    ),
    path(
        'dashboard/customers/<int:pk>/email/',
        send_customer_email,
        name='send_customer_email',
    ),
        # Bulk import job management
    path(
        'dashboard/product-importer/jobs/bulk/',
        importer_views.bulk_manage_import_jobs,
        name='bulk_manage_import_jobs',
    ),
    path(
    'manage_products/<int:product_id>/edit/',
    views.edit_product,
    name='edit_product',
),

]
