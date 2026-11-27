# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib import admin

from .models import Order, OrderEvent, Product, SupplierLedger


class ReadOnly(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("code", "kind", "base", "bonus", "price_kzt", "cost_coins", "active", "sort")
    list_filter = ("kind", "active")
    search_fields = ("code", "title_ru", "title_kz")


@admin.register(Order)
class OrderAdmin(ReadOnly):
    list_display = ("number", "user", "product", "amount_kzt", "status", "created_at")
    list_filter = ("status", "channel")
    search_fields = ("number", "game_id", "user__username")


@admin.register(OrderEvent)
class OrderEventAdmin(ReadOnly):
    list_display = ("order", "action", "from_status", "to_status", "actor", "created_at")
    list_filter = ("action",)


@admin.register(SupplierLedger)
class SupplierLedgerAdmin(ReadOnly):
    list_display = ("kind", "amount_coins", "order", "actor", "created_at")
