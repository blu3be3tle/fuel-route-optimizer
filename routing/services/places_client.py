
import requests

from django.conf import settings


class GeoapifyPlacesClient:
    BASE_URL = "https://api.geoapify.com/v2/places"

    FUEL_CATEGORY = "service.vehicle.fuel"

    def __init__(self):
        self.api_key = settings.GEOAPIFY_API_KEY

        if not self.api_key:
            raise ValueError("GEOAPIFY_API_KEY is not configured.")

        self.session = requests.Session()

    def find_fuel_stations(
        self,
        route_geometry,
        buffer_meters=2000,
        limit=500,
    ):

        if route_geometry.get("type") not in {
            "LineString",
            "MultiLineString",
        }:
            raise ValueError(
                "Expected a GeoJSON LineString or MultiLineString."
            )

        coordinates = route_geometry.get("coordinates", [])

        if not coordinates:
            raise ValueError("Route geometry has no coordinates.")

        if not 0 < buffer_meters <= 100_000:
            raise ValueError("Invalid route search buffer.")

        if not 1 <= limit <= 500:
            raise ValueError("Limit must be between 1 and 500.")

        payload = {
            "categories": [self.FUEL_CATEGORY],
            "filter": {
                "type": "polyline",
                "geometry": route_geometry,
                "buffer": buffer_meters,
            },
            "limit": limit,
            "lang": "en",
        }

        response = self.session.post(
            self.BASE_URL,
            params={"apiKey": self.api_key},
            json=payload,
            timeout=30,
        )

        if not response.ok:
            raise RuntimeError(
                f"Geoapify Places API error "
                f"({response.status_code}): {response.text}"
            )

        data = response.json()

        if data.get("type") != "FeatureCollection":
            raise ValueError("Unexpected Geoapify response format.")

        return data.get("features", [])
