from django.contrib import admin

from .models import FuelStation


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = (
        "opis_id",
        "name",
        "city",
        "state",
        "retail_price",
        "price_observations",
        "latitude",
        "longitude",
        "geocoding_status",
        "geocoding_rejection_reason",
    )

    list_filter = ("state", "geocoding_status", "geocoding_rejection_reason")
    search_fields = ("name", "city", "address", "opis_id")
    ordering = ("opis_id",)
    readonly_fields = ("created_at", "updated_at")
