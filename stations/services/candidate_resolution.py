from math import isfinite

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from stations.models import FuelStation, StationCandidateResolutionEvent
from stations.services.matching import names_match


@transaction.atomic
def resolve_ambiguous_candidate(
    station_id,
    *,
    resolver,
    candidate_index,
    evidence_note,
    evidence_source,
    confirm_identity,
    confirm_location,
):
    if (not getattr(resolver, "is_authenticated", False)
            or not resolver.has_perm("stations.change_fuelstation")):
        raise PermissionDenied(
            "Candidate resolution requires station change permission.")
    if confirm_identity is not True or confirm_location is not True:
        raise ValidationError(
            "Explicit identity and location confirmations are required.")
    if not isinstance(evidence_note, str) or not evidence_note.strip():
        raise ValidationError("An evidence note is required.")
    if not isinstance(evidence_source, str) or not evidence_source.strip():
        raise ValidationError("An evidence source is required.")
    if (isinstance(candidate_index, bool)
            or not isinstance(candidate_index, int)
            or candidate_index < 0):
        raise ValidationError("Select a valid saved candidate.")

    station = FuelStation.objects.select_for_update().get(pk=station_id)
    if (station.geocoding_status != "review"
            or station.geocoding_rejection_reason != "ambiguous"):
        raise ValidationError(
            "Only ambiguous review-status stations can be resolved.")

    candidates = station.geocoding_candidates
    if (not isinstance(candidates, list)
            or candidate_index >= len(candidates)):
        raise ValidationError("Select a valid saved candidate.")
    candidate = candidates[candidate_index]
    if not isinstance(candidate, dict):
        raise ValidationError("The selected candidate evidence is invalid.")

    name = candidate.get("name")
    address = candidate.get("formatted")
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("The selected candidate has no valid name.")
    if not isinstance(address, str) or not address.strip():
        raise ValidationError("The selected candidate has no valid address.")
    try:
        latitude = float(candidate["latitude"])
        longitude = float(candidate["longitude"])
    except (KeyError, TypeError, ValueError):
        raise ValidationError(
            "The selected candidate has invalid coordinates.")
    if (not isfinite(latitude) or not isfinite(longitude)
            or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180):
        raise ValidationError(
            "The selected candidate has invalid coordinates.")
    if not names_match(station.name, name):
        raise ValidationError(
            "The selected candidate name does not match the station identity.")

    original_snapshot = {
        "station": {
            "opis_id": station.opis_id,
            "name": station.name,
            "address": station.address,
            "city": station.city,
            "state": station.state,
            "latitude": station.latitude,
            "longitude": station.longitude,
        },
        "geocoding": {
            "provider": station.geocoding_provider,
            "status": station.geocoding_status,
            "rejection_reason": station.geocoding_rejection_reason,
            "confidence": station.geocoding_confidence,
            "city_confidence": station.geocoding_city_confidence,
            "street_confidence": station.geocoding_street_confidence,
            "match_type": station.geocoding_match_type,
            "result_type": station.geocoding_result_type,
            "matched_name": station.geocoding_matched_name,
            "matched_address": station.matched_address,
            "geocoded_at": (station.geocoded_at.isoformat()
                            if station.geocoded_at else None),
            "candidates": station.geocoding_candidates,
        },
    }
    event = StationCandidateResolutionEvent.objects.create(
        station=station,
        resolved_by=resolver,
        resolved_at=timezone.now(),
        candidate_index=candidate_index,
        selected_candidate=candidate,
        original_geocoding_snapshot=original_snapshot,
        evidence_note=evidence_note.strip(),
        evidence_source=evidence_source.strip(),
        identity_confirmed=True,
        location_confirmed=True,
    )

    station.geocoding_matched_name = name.strip()
    station.matched_address = address.strip()
    station.latitude = latitude
    station.longitude = longitude
    station.save(update_fields=[
        "geocoding_matched_name", "matched_address", "latitude", "longitude",
        "updated_at",
    ])
    return event
