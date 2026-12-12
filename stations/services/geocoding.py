
import requests

from django.conf import settings


class GeoapifyClient:
    BASE_URL = "https://api.geoapify.com/v1/geocode/search"

    def __init__(self):
        self.api_key = settings.GEOAPIFY_API_KEY

        if not self.api_key:
            raise ValueError("GEOAPIFY_API_KEY is not configured.")

    def geocode_station(self, station):
        query = (
            f"{station.address}, "
            f"{station.city}, "
            f"{station.state}, USA"
        )

        params = {
            "text": query,
            "filter": "countrycode:us",
            "limit": 3,
            "format": "json",
            "apiKey": self.api_key,
        }

        response = requests.get(
            self.BASE_URL,
            params=params,
            timeout=15,
        )

        response.raise_for_status()

        results = response.json().get("results", [])

        if not results:
            return None

        state_matches = [
            result for result in results
            if result.get("state_code", "").upper() == station.state
        ]

        candidates = state_matches or results

        if not state_matches:
            return None

        result = candidates[0]
        rank = result.get("rank", {})

        return {
            "latitude": result.get("lat"),
            "longitude": result.get("lon"),
            "confidence": rank.get("confidence"),
            "matched_address": result.get("formatted"),
            "provider": "geoapify",
        }
