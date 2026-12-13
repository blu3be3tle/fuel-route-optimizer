from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import path, reverse

from .forms import ManualVerificationForm
from .models import FuelStation, StationVerificationEvent
from .services.verification import manually_verify_station


class StationVerificationEventInline(admin.TabularInline):
    model = StationVerificationEvent
    extra = 0
    can_delete = False
    fields = (
        "verified_at", "verified_by", "method", "evidence_source",
        "evidence_note", "measured_distance_meters", "station_snapshot",
    )
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm("stations.change_fuelstation")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = (
        "opis_id", "name", "city", "state", "retail_price",
        "price_observations", "latitude", "longitude", "geocoding_status",
        "geocoding_rejection_reason",
    )
    list_filter = ("state", "geocoding_status", "geocoding_rejection_reason")
    search_fields = ("name", "city", "address", "opis_id")
    ordering = ("opis_id",)
    actions = ("start_manual_verification",)
    inlines = (StationVerificationEventInline,)
    provenance_fields = (
        "geocoding_status", "geocoding_rejection_reason", "geocoding_provider",
        "geocoding_confidence", "geocoding_city_confidence",
        "geocoding_street_confidence", "geocoding_match_type",
        "geocoding_result_type", "geocoding_matched_name",
        "geocoding_candidates", "matched_address", "geocoded_at",
    )
    readonly_fields = ("created_at", "updated_at") + provenance_fields

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj and obj.geocoding_status == "verified":
            fields.extend(("name", "address", "city", "state", "latitude", "longitude"))
        return tuple(dict.fromkeys(fields))

    @admin.action(description="Manually verify one selected station")
    def start_manual_verification(self, request, queryset):
        if queryset.count() != 1:
            self.message_user(
                request,
                "Select exactly one station for manual verification.",
                level=messages.ERROR,
            )
            return None
        station = queryset.get()
        if station.geocoding_status != "review":
            self.message_user(
                request, "Only review-status stations can be verified.",
                level=messages.ERROR,
            )
            return None
        url = reverse("admin:stations_fuelstation_manual_verify", args=[station.pk])
        return HttpResponseRedirect(url)

    def get_urls(self):
        custom_urls = [
            path(
                "<path:object_id>/manual-verify/",
                self.admin_site.admin_view(self.manual_verify_view),
                name="stations_fuelstation_manual_verify",
            ),
        ]
        return custom_urls + super().get_urls()

    def manual_verify_view(self, request, object_id):
        station = get_object_or_404(FuelStation, pk=object_id)
        if not self.has_change_permission(request, station):
            raise PermissionDenied
        if station.geocoding_status != "review":
            self.message_user(request, "Only review-status stations can be verified.",
                               level=messages.ERROR)
            return HttpResponseRedirect(reverse("admin:stations_fuelstation_change",
                                                args=[station.pk]))

        form = ManualVerificationForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            try:
                event = manually_verify_station(
                    station.pk,
                    verifier=request.user,
                    evidence_note=form.cleaned_data["evidence_note"],
                    evidence_source=form.cleaned_data["evidence_source"],
                    confirm_identity=form.cleaned_data["confirm_identity"],
                    confirm_location=form.cleaned_data["confirm_location"],
                    measured_distance_meters=form.cleaned_data[
                        "measured_distance_meters"],
                )
            except ValidationError as exc:
                form.add_error(None, "; ".join(exc.messages))
            else:
                self.message_user(
                    request,
                    f"Station manually verified. Audit event {event.pk} recorded.",
                    level=messages.SUCCESS,
                )
                return HttpResponseRedirect(reverse(
                    "admin:stations_fuelstation_change", args=[station.pk]
                ))

        context = {
            **self.admin_site.each_context(request),
            "title": "Manually verify station",
            "opts": self.model._meta,
            "station": station,
            "form": form,
        }
        return render(request, "admin/stations/fuelstation/manual_verify.html", context)
