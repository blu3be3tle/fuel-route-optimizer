import re

import requests

from django.conf import settings


GENERIC_WORDS = {
    "gas", "fuel", "station", "stations", "travel",
    "center", "centers", "stop", "market", "markets",
    "store", "stores", "petroleum", "oil", "inc", "llc",
}


def normalize_name(value):
    value = (value or "").lower().replace("&", " ")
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
            raise ValueError("GEOAPIFY_API_KEY is not configured.")

        self.session = requests.Session()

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

        response = self.session.get(
            self.BASE_URL,
            params=params,
            timeout=15,
        )
        response.raise_for_status()

        results = response.json().get("results", [])

        candidates = []

        for result in results:
            if result.get("country_code") != "us":
                continue

            if result.get("state_code", "").upper() != station.state:
                continue

            result_city = (result.get("city") or "").lower()
            if result_city != station.city.lower():
                continue

            result_name = result.get("name") or ""
            station_tokens = normalize_name(station.name)
            result_tokens = normalize_name(result_name)

            if not station_tokens.intersection(result_tokens):
                continue

            candidates.append(result)

        if not candidates:
            return self._empty_result("rejected")

        best = max(
            candidates,
            key=lambda item: item.get("rank", {}).get(
                "confidence", 0
            ),
        )

        rank = best.get("rank", {})

        return {
            "status": "review",
            "latitude": best.get("lat"),
            "longitude": best.get("lon"),
            "confidence": rank.get("confidence"),
            "city_confidence": rank.get("confidence_city_level"),
            "street_confidence": rank.get("confidence_street_level"),
            "match_type": rank.get("match_type"),
            "result_type": best.get("result_type"),
            "matched_address": best.get("formatted"),
            "provider": "geoapify",
        }

    @staticmethod
    def _empty_result(status):
        return {
            "status": status,
            "latitude": None,
            "longitude": None,
            "confidence": None,
            "city_confidence": None,
            "street_confidence": None,
            "match_type": None,
            "result_type": None,
            "matched_address": None,
            "provider": "geoapify",
        }

    def geocode_location(self, location):
        params = {
            "text": location,
            "filter": "countrycode:us",
            "limit": 1,
            "format": "json",
            "apiKey": self.api_key,
        }

        response = self.session.get(
            self.BASE_URL,
            params=params,
            timeout=15,
        )
        response.raise_for_status()

        results = response.json().get("results", [])

        if not results:
            raise ValueError(
                f"Could not find US location: {location}"
            )

        result = results[0]

        return {
            "latitude": result["lat"],
            "longitude": result["lon"],
            "formatted": result.get("formatted"),
        }
