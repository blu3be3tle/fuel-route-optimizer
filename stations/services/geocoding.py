import re
from math import isfinite

import requests

from config.exceptions import ExternalProviderError, ProviderConfigurationError
from django.conf import settings


HIGHWAY_ADDRESS_RE = re.compile(
    r"\b(?:I|US|U\.S\.|SR|STATE ROUTE|HIGHWAY|HWY|EXIT|INTERCHANGE)\b"
    r"|\b(?:I|US|SR)-\d+\b|[&/]",
    re.IGNORECASE,
)


GENERIC_WORDS = {
    "gas", "fuel", "station", "stations", "travel",
    "center", "centers", "stop", "market", "markets",
    "store", "stores", "petroleum", "oil", "inc", "llc",
}


def normalize_name(value):
    value = str(value or "").lower().replace("&", " ")
    value = re.sub(r"[^a-z0-9\s]", " ", value)

    return {
        token for token in value.split()
        if token not in GENERIC_WORDS and not token.isdigit()
    }


class GeoapifyClient:
    BASE_URL = "https://api.geoapify.com/v1/geocode/search"

    def __init__(self):
        self.api_key = settings.GEOAPIFY_API_KEY

        if not self.api_key:
            raise ProviderConfigurationError(
                "GEOAPIFY_API_KEY is not configured.")

        self.session = requests.Session()

    def _get_results(self, params):
        try:
            response = self.session.get(
                self.BASE_URL,
                params=params,
                timeout=15,
            )
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as exc:
            raise ExternalProviderError(
                "Geoapify geocoding request failed.") from exc
        except ValueError as exc:
            raise ExternalProviderError(
                "Geoapify geocoding returned invalid JSON.") from exc

        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise ExternalProviderError(
                "Geoapify geocoding returned an unexpected response.")
        return data["results"]

    @staticmethod
    def _candidate_evidence(candidate):
        rank = candidate.get("rank") or {}
        return {
            "name": candidate.get("name"),
            "formatted": candidate.get("formatted"),
            "latitude": candidate.get("lat"),
            "longitude": candidate.get("lon"),
            "confidence": rank.get("confidence"),
            "city_confidence": rank.get("confidence_city_level"),
            "street_confidence": rank.get("confidence_street_level"),
            "match_type": rank.get("match_type"),
            "result_type": candidate.get("result_type"),
        }

    def geocode_station(self, station):
        params = {
            "name": station.name,
            "city": station.city,
            "state": station.state,
            "country": "United States",
            "type": "amenity",
            "format": "json",
            "limit": 5,
            "apiKey": self.api_key,
        }
        address = (station.address or "").strip()
        if address and not HIGHWAY_ADDRESS_RE.search(address):
            params["street"] = address

        results = self._get_results(params)
        if not results:
            return self._empty_result("rejected", "no_result")

        country_results = [
            item for item in results
            if str(item.get("country_code", "")).lower() == "us"
        ]
        if not country_results:
            return self._empty_result("rejected", "country_mismatch")

        state_results = [
            item for item in country_results
            if str(item.get("state_code", "")).upper() == station.state.upper()
        ]
        if not state_results:
            return self._empty_result("rejected", "state_mismatch")

        city_results = [
            item for item in state_results
            if str(item.get("city") or "").strip().casefold()
            == station.city.strip().casefold()
        ]
        if not city_results:
            return self._empty_result("rejected", "city_mismatch")

        station_tokens = normalize_name(station.name)
        identity_results = [
            item for item in city_results
            if station_tokens.intersection(normalize_name(item.get("name")))
        ]
        if not identity_results:
            return self._empty_result("rejected", "identity_mismatch")

        candidates = []
        invalid_coordinate_candidates = 0
        for item in identity_results:
            try:
                latitude = float(item.get("lat"))
                longitude = float(item.get("lon"))
            except (TypeError, ValueError):
                invalid_coordinate_candidates += 1
                continue
            if (not isfinite(latitude) or not isfinite(longitude)
                    or not -90 <= latitude <= 90
                    or not -180 <= longitude <= 180):
                invalid_coordinate_candidates += 1
                continue
            item["lat"], item["lon"] = latitude, longitude
            candidates.append(item)

        if not candidates:
            result = self._empty_result("rejected", "invalid_coordinates")
            result["invalid_coordinate_candidates"] = invalid_coordinate_candidates
            return result

        best = max(candidates, key=lambda item: item.get(
            "rank", {}).get("confidence", 0) or 0)

        best_confidence = best.get("rank", {}).get("confidence", 0) or 0
        equally_ranked = [
            candidate for candidate in candidates
            if (candidate.get("rank", {}).get("confidence", 0) or 0)
            == best_confidence
        ]
        distinct_top_locations = {
            (candidate["lat"], candidate["lon"])
            for candidate in equally_ranked
        }
        if len(distinct_top_locations) > 1:
            result = self._empty_result("review", "ambiguous")
            result.update({
                "matched_name": best.get("name"),
                "matched_address": best.get("formatted"),
                "confidence": best_confidence,
                "provider": "geoapify",
                "ambiguous": True,
                "candidate_count": len(candidates),
                "candidates": [self._candidate_evidence(item)
                               for item in candidates],
            })
            return result

        rank = best.get("rank", {})

        return {
            # A geocoder candidate is never identity/distance verification.
            "status": "review",
            "reason": None,
            "matched_name": best.get("name"),
            "latitude": best["lat"],
            "longitude": best["lon"],
            "confidence": rank.get("confidence"),
            "city_confidence": rank.get("confidence_city_level"),
            "street_confidence": rank.get("confidence_street_level"),
            "match_type": rank.get("match_type"),
            "result_type": best.get("result_type"),
            "matched_address": best.get("formatted"),
            "provider": "geoapify",
            "ambiguous": False,
            "candidate_count": len(candidates),
            "candidates": [self._candidate_evidence(item)
                           for item in candidates],
        }

    @staticmethod
    def _empty_result(status, reason=None):
        return {
            "status": status,
            "reason": reason,
            "matched_name": None,
            "latitude": None,
            "longitude": None,
            "confidence": None,
            "city_confidence": None,
            "street_confidence": None,
            "match_type": None,
            "result_type": None,
            "matched_address": None,
            "provider": "geoapify",
            "ambiguous": False,
            "candidate_count": 0,
            "candidates": [],
            "invalid_coordinate_candidates": 0,
        }

    def geocode_location(self, location):
        params = {
            "text": location,
            "filter": "countrycode:us",
            "limit": 1,
            "format": "json",
            "apiKey": self.api_key,
        }

        results = self._get_results(params)

        if not results:
            raise ValueError(
                f"Could not find US location: {location}"
            )

        result = results[0]
        try:
            latitude = float(result["lat"])
            longitude = float(result["lon"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ExternalProviderError(
                "Geoapify returned invalid location coordinates.") from exc
        if (not isfinite(latitude) or not isfinite(longitude)
                or not -90 <= latitude <= 90
                or not -180 <= longitude <= 180):
            raise ExternalProviderError(
                "Geoapify returned invalid location coordinates.")

        return {
            "latitude": latitude,
            "longitude": longitude,
            "formatted": result.get("formatted"),
        }
