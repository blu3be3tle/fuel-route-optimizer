
from django.core.validators import MinValueValidator
from django.conf import settings
from django.db import models


class FuelStation(models.Model):

    opis_id = models.BigIntegerField(unique=True, db_index=True)

    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, db_index=True)

    rack_id = models.BigIntegerField(null=True, blank=True)

    retail_price = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        validators=[MinValueValidator(0)],
    )

    min_observed_price = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        validators=[MinValueValidator(0)],
    )
    max_observed_price = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        validators=[MinValueValidator(0)],
    )
    price_observations = models.PositiveIntegerField(default=1)

    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    geocoding_provider = models.CharField(
        max_length=50,
        null=True,
        blank=True,
    )

    geocoding_confidence = models.FloatField(
        null=True,
        blank=True,
    )

    matched_address = models.CharField(
        max_length=500,
        null=True,
        blank=True,
    )

    geocoded_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    geocoding_match_type = models.CharField(
        max_length=50,
        null=True,
        blank=True,
    )

    geocoding_result_type = models.CharField(
        max_length=50,
        null=True,
        blank=True,
    )

    geocoding_city_confidence = models.FloatField(
        null=True,
        blank=True,
    )

    geocoding_street_confidence = models.FloatField(
        null=True,
        blank=True,
    )

    geocoding_status = models.CharField(
        max_length=20,
        choices=[
            ("verified", "Verified"),
            ("review", "Needs Review"),
            ("rejected", "Rejected"),
        ],
        null=True,
        blank=True,
        db_index=True,
    )

    geocoding_rejection_reason = models.CharField(
        max_length=40,
        null=True,
        blank=True,
    )

    geocoding_matched_name = models.CharField(
        max_length=255,
        null=True,
        blank=True,
    )
    geocoding_candidates = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["opis_id"]
        indexes = [
            models.Index(fields=["state", "city"]),
            models.Index(fields=["retail_price"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.city}, {self.state})"


class StationVerificationEvent(models.Model):
    station = models.ForeignKey(
        FuelStation,
        on_delete=models.PROTECT,
        related_name="verification_events",
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="station_verification_events",
    )
    verified_at = models.DateTimeField(auto_now_add=True)
    method = models.CharField(max_length=32, default="manual_admin")
    evidence_note = models.TextField()
    evidence_source = models.CharField(max_length=500)
    measured_distance_meters = models.FloatField(null=True, blank=True)
    station_snapshot = models.JSONField(default=dict)

    class Meta:
        ordering = ("-verified_at", "-pk")

    def __str__(self):
        return f"Manual verification of {self.station_id} by {self.verified_by}"


class StationCandidateResolutionEvent(models.Model):
    station = models.ForeignKey(
        FuelStation,
        on_delete=models.PROTECT,
        related_name="candidate_resolution_events",
    )
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="station_candidate_resolution_events",
    )
    resolved_at = models.DateTimeField(auto_now_add=True)
    candidate_index = models.PositiveIntegerField()
    selected_candidate = models.JSONField(default=dict)
    original_geocoding_snapshot = models.JSONField(default=dict)
    evidence_note = models.TextField()
    evidence_source = models.CharField(max_length=500)
    identity_confirmed = models.BooleanField(default=False)
    location_confirmed = models.BooleanField(default=False)

    class Meta:
        ordering = ("-resolved_at", "-pk")

    def __str__(self):
        return (f"Candidate {self.candidate_index} resolution of "
                f"{self.station_id} by {self.resolved_by}")
