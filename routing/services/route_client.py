
import requests

from django.conf import settings


class OpenRouteServiceClient:
    BASE_URL = (
        "https://api.heigit.org/openrouteservice/"
        "v2/directions/driving-car/geojson"
    )

    def __init__(self):
        self.api_key = settings.ORS_API_KEY

        if not self.api_key:
            raise ValueError("ORS_API_KEY is not configured.")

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

        response = self.session.post(
            self.BASE_URL,
            json=payload,
            headers=headers,
            timeout=30,
        )

        if not response.ok:
            raise RuntimeError(
                f"OpenRouteService error ({response.status_code}): "
                f"{response.text}"
            )

        data = response.json()

        if not data.get("features"):
            raise ValueError("No route returned by OpenRouteService.")

        feature = data["features"][0]
        properties = feature["properties"]
        summary = properties["summary"]

        return {
            "geometry": feature["geometry"],
            "distance_meters": summary["distance"],
            "duration_seconds": summary["duration"],
        }
