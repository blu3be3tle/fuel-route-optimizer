
import requests

from django.conf import settings


class GeoapifyClient:
    BASE_URL = "https://api.geoapify.com/v1/geocode/search"

    ACCEPTED_RESULT_TYPES = {"amenity", "building"}

    def __init__(self):
        self.api_key = settings.GEOAPIFY_API_KEY

        if not self.api_key:
            raise ValueError("GEOAPIFY_API_KEY is not configured.")

        self.session = requests.Session()

    def geocode_station(self, station):
        query = (
            f"{station.name}, "
            f"{station.address}, "
            f"{station.city}, "
            f"{station.state}, USA"
        )

        params = {
            "text": query,
            "filter": "countrycode:us",
            "limit": 5,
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
            return self._empty_result("rejected")

        state_matches = [
            result for result in results
            if result.get("country_code") == "us"
            and result.get("state_code", "").upper() == station.state
        ]

        if not state_matches:
            return self._empty_result("rejected")

        precise_matches = [
            result for result in state_matches
            if result.get("result_type") in self.ACCEPTED_RESULT_TYPES
        ]

        if not precise_matches:
            return self._build_result(
                state_matches[0],
                status="review",
            )

        best = max(
            precise_matches,
            key=lambda result: result.get("rank", {}).get(
                "confidence", 0
            ),
        )

        rank = best.get("rank", {})
        confidence = rank.get("confidence", 0)

        status = (
            "verified"
            if confidence >= 0.70
            else "review"
        )

        return self._build_result(best, status)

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

    @staticmethod
    def _build_result(result, status):
        rank = result.get("rank", {})

        return {
            "status": status,
            "latitude": result.get("lat"),
            "longitude": result.get("lon"),
            "confidence": rank.get("confidence"),
            "city_confidence": rank.get("confidence_city_level"),
            "street_confidence": rank.get("confidence_street_level"),
            "match_type": rank.get("match_type"),
            "result_type": result.get("result_type"),
            "matched_address": result.get("formatted"),
            "provider": "geoapify",
        }
