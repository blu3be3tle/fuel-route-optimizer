
import math

import requests

from config.exceptions import ExternalProviderError, ProviderConfigurationError
from django.conf import settings


class OpenRouteServiceClient:
    BASE_URL = (
        "https://api.heigit.org/openrouteservice/"
        "v2/directions/driving-car/geojson"
    )

    def __init__(self):
        self.api_key = settings.ORS_API_KEY

        if not self.api_key:
            raise ProviderConfigurationError("ORS_API_KEY is not configured.")

        self.session = requests.Session()

    def get_route(self, start, finish):

        payload = {
            "coordinates": [
                list(start),
                list(finish),
            ],
        }

        headers = {
            "Authorization": self.api_key,
            "Content-Type": "application/json",
        }

        try:
            response = self.session.post(
                self.BASE_URL,
                json=payload,
                headers=headers,
                timeout=30,
            )
        except requests.RequestException as exc:
            raise ExternalProviderError(
                "OpenRouteService request failed.") from exc

        if not response.ok:
            raise ExternalProviderError(
                f"OpenRouteService returned HTTP {response.status_code}.")

        try:
            data = response.json()
        except ValueError as exc:
            raise ExternalProviderError(
                "OpenRouteService returned invalid JSON.") from exc

        if not isinstance(data, dict) or not data.get("features"):
            raise ExternalProviderError(
                "OpenRouteService returned no route.")

        try:
            feature = data["features"][0]
            geometry = feature["geometry"]
            properties = feature["properties"]
            summary = properties["summary"]
            distance_meters = float(summary["distance"])
            duration_seconds = float(summary["duration"])
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise ExternalProviderError(
                "OpenRouteService returned an incomplete route.") from exc

        if (not math.isfinite(distance_meters) or distance_meters <= 0
                or not math.isfinite(duration_seconds) or duration_seconds < 0
                or not isinstance(geometry, dict)
                or geometry.get("type") != "LineString"
                or not isinstance(geometry.get("coordinates"), list)
                or len(geometry["coordinates"]) < 2):
            raise ExternalProviderError(
                "OpenRouteService returned invalid route data.")

        return {
            "geometry": geometry,
            "distance_meters": distance_meters,
            "duration_seconds": duration_seconds,
        }
