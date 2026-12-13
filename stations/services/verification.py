from math import isfinite

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from stations.models import FuelStation, StationVerificationEvent
from stations.services.matching import names_match


@transaction.atomic
def manually_verify_station(
    station_id,
    *,
    verifier,
    evidence_note,
    evidence_source,
    confirm_identity,
    confirm_location,
    measured_distance_meters=None,
):

    if (not getattr(verifier, "is_authenticated", False)
            or not verifier.has_perm("stations.change_fuelstation")):
        raise PermissionDenied(
            "Station verification requires station change permission.")
    if confirm_identity is not True or confirm_location is not True:
        raise ValidationError(
            "Explicit identity and location confirmations are required.")
    if not isinstance(evidence_note, str) or not evidence_note.strip():
        raise ValidationError("An evidence note is required.")
    if not isinstance(evidence_source, str) or not evidence_source.strip():
        raise ValidationError("An evidence source is required.")
    if measured_distance_meters is not None:
        try:
            measured_distance_meters = float(measured_distance_meters)
        except (TypeError, ValueError):
            raise ValidationError(
                "Measured distance must be a non-negative number.")
        if not isfinite(measured_distance_meters) or measured_distance_meters < 0:
            raise ValidationError(
                "Measured distance must be a non-negative number.")

    station = FuelStation.objects.select_for_update().get(pk=station_id)
    if station.geocoding_status != "review":
        raise ValidationError(
            "Only stations in review can be manually verified.")
    try:
        latitude, longitude = float(station.latitude), float(station.longitude)
    except (TypeError, ValueError):
        raise ValidationError("Valid station coordinates are required.")
    if (not isfinite(latitude) or not isfinite(longitude)
            or not -90 <= latitude <= 90 or not -180 <= longitude <= 180):
        raise ValidationError("Valid station coordinates are required.")

    if not all((station.name.strip(), station.city.strip(), station.state.strip())):
        raise ValidationError(
            "Station name, city, and state are required for identity validation.")
    provider_name = station.geocoding_matched_name
    if not provider_name and station.matched_address:
        provider_name = station.matched_address.split(",", 1)[0].strip()
    if not provider_name or not names_match(station.name, provider_name):
        raise ValidationError(
            "Station identity does not match the stored geocoding result.")

    event = StationVerificationEvent.objects.create(
        station=station,
        verified_by=verifier,
        verified_at=timezone.now(),
        method="manual_admin",
        evidence_note=evidence_note.strip(),
        evidence_source=evidence_source.strip(),
        measured_distance_meters=measured_distance_meters,
        station_snapshot={
            "opis_id": station.opis_id,
            "name": station.name,
            "address": station.address,
            "city": station.city,
            "state": station.state,
            "latitude": latitude,
            "longitude": longitude,
            "geocoding_provider": station.geocoding_provider,
            "geocoding_matched_name": station.geocoding_matched_name,
            "matched_address": station.matched_address,
            "geocoding_confidence": station.geocoding_confidence,
            "geocoding_city_confidence": station.geocoding_city_confidence,
            "geocoding_street_confidence": station.geocoding_street_confidence,
            "geocoding_match_type": station.geocoding_match_type,
            "geocoding_result_type": station.geocoding_result_type,
            "geocoding_rejection_reason": station.geocoding_rejection_reason,
            "geocoding_candidates": station.geocoding_candidates,
            "geocoded_at": (station.geocoded_at.isoformat()
                            if station.geocoded_at else None),
        },
    )
    station.geocoding_status = "verified"
    station.save(update_fields=["geocoding_status", "updated_at"])
    return event
