import re
from math import atan2, cos, radians, sin, sqrt


GENERIC_WORDS = {
    "gas", "fuel", "station", "stations", "travel",
    "center", "centers", "stop", "market", "markets",
    "store", "stores", "petroleum", "oil", "inc",
    "llc", "the",
}


def normalize_name(value):
    value = str(value or "").lower().replace("&", " ")
    value = value.replace("'", "")
    value = re.sub(r"[^a-z0-9\s]", " ", value)

    return {
        token
        for token in value.split()
        if token not in GENERIC_WORDS
        and not token.isdigit()
    }


def names_match(csv_name, places_name):
    csv_tokens = normalize_name(csv_name)
    places_tokens = normalize_name(places_name or "")

    if not csv_tokens or not places_tokens:
        return False

    return bool(csv_tokens & places_tokens)


def haversine_meters(lat1, lon1, lat2, lon2):
    earth_radius = 6_371_000

    lat1, lon1, lat2, lon2 = map(
        radians, [lat1, lon1, lat2, lon2]
    )

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        sin(dlat / 2) ** 2
        + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    )

    return earth_radius * 2 * atan2(
        sqrt(a), sqrt(1 - a)
    )


def compare_station_to_place(station, feature):
    properties = feature.get("properties", {})
    coordinates = feature.get("geometry", {}).get(
        "coordinates", []
    )

    if (
        station.latitude is None
        or station.longitude is None
        or len(coordinates) != 2
    ):
        return {
            "status": "rejected",
            "reason": "Missing station or Places coordinates",
        }

    places_lon, places_lat = coordinates

    distance = haversine_meters(
        station.latitude,
        station.longitude,
        places_lat,
        places_lon,
    )

    place_name = properties.get("name", "")
    identity_matches = names_match(station.name, place_name)

    if not identity_matches:
        return {
            "status": "rejected",
            "reason": "Business name does not match",
            "distance_meters": round(distance),
            "place_name": place_name,
        }

    if distance <= 100:
        status = "verified"
    elif distance <= 300:
        status = "review"
    else:
        status = "rejected"

    return {
        "status": status,
        "reason": (
            "Name and location match"
            if status == "verified"
            else "Name matches but location needs review"
            if status == "review"
            else "Station is too far from Places result"
        ),
        "distance_meters": round(distance),
        "place_name": place_name,
        "place_address": properties.get("formatted"),
    }


def match_route_stations(features):
    from stations.models import FuelStation

    stations = FuelStation.objects.filter(
        latitude__isnull=False,
        longitude__isnull=False,
        geocoding_status="verified",
    )

    candidates = []

    for feature_index, feature in enumerate(features):
        for station in stations:
            result = compare_station_to_place(station, feature)

            if result["status"] == "verified":
                candidates.append({
                    "station": station,
                    "feature": feature,
                    "feature_index": feature_index,
                    "distance_meters": result["distance_meters"],
                    "place_name": result["place_name"],
                    "place_address": result.get("place_address"),
                })

    candidates.sort(key=lambda item: item["distance_meters"])

    matched_station_ids = set()
    matched_feature_indices = set()
    matches = []

    for candidate in candidates:
        station_id = candidate["station"].opis_id
        feature_index = candidate["feature_index"]

        if station_id in matched_station_ids:
            continue

        if feature_index in matched_feature_indices:
            continue

        matched_station_ids.add(station_id)
        matched_feature_indices.add(feature_index)
        matches.append(candidate)

    return matches
