# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from importlib import import_module

from django.shortcuts import redirect
from django.urls import path

from .access import store_admin_view

MODULES = ['views_catalog', 'views_checkout', 'views_orders', 'miniapp', 'admin_orders', 'admin_purchasing', 'admin_catalog', 'admin_payments', 'admin_analytics', 'admin_customers', 'admin_journal', 'admin_settings', 'webhook', 'cron']


@store_admin_view
def admin_root(request):
    return redirect("store_admin_orders")


urlpatterns = [path("admin/", admin_root, name="store_admin")]
for _name in MODULES:
    urlpatterns += import_module(f"store.{_name}").urlpatterns
