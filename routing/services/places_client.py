
import json

import requests

from config.exceptions import ExternalProviderError, ProviderConfigurationError
from django.conf import settings


class GeoapifyPlacesClient:
    BASE_URL = "https://api.geoapify.com/v2/places"

    FUEL_CATEGORY = "service.vehicle.fuel"

    MAX_FILTER_GEOMETRY_BYTES = 80 * 1024

    @staticmethod
    def _simplify_line(coordinates, tolerance):
        if len(coordinates) <= 2:
            return list(coordinates)
        tolerance_squared = tolerance * tolerance
        keep = {0, len(coordinates) - 1}
        segments = [(0, len(coordinates) - 1)]
        while segments:
            start, end = segments.pop()
            ax, ay = coordinates[start][:2]
            bx, by = coordinates[end][:2]
            dx, dy = bx - ax, by - ay
            length_squared = dx * dx + dy * dy
            farthest_index, farthest_distance = None, tolerance_squared
            for index in range(start + 1, end):
                px, py = coordinates[index][:2]
                if length_squared:
                    projection = max(0.0, min(1.0,
                                              ((px - ax) * dx + (py - ay) * dy) / length_squared))
                    nearest_x, nearest_y = ax + projection * dx, ay + projection * dy
                else:
                    nearest_x, nearest_y = ax, ay
                distance = (px - nearest_x) ** 2 + (py - nearest_y) ** 2
                if distance > farthest_distance:
                    farthest_index, farthest_distance = index, distance
            if farthest_index is not None:
                keep.add(farthest_index)
                segments.extend(
                    ((start, farthest_index), (farthest_index, end)))
        return [coordinates[index] for index in sorted(keep)]

    @classmethod
    def _geometry_bytes(cls, geometry):
        return len(json.dumps(geometry, separators=(",", ":"),
                              ensure_ascii=False).encode("utf-8"))

    @classmethod
    def _simplify_geometry(cls, geometry):
        """Create a request-only simplified copy within Geoapify's byte limit."""
        kind = geometry["type"]
        original = geometry["coordinates"]
        lines = [original] if kind == "LineString" else original

        total_points = sum(len(line) for line in lines)
        stride = max(1, (total_points + 5999) // 6000)
        base_lines = [
            list(line) if stride == 1 else line[::stride][:-1] + [line[-1]]
            for line in lines
        ]
        tolerance = 0.01
        simplified_lines = [cls._simplify_line(line, tolerance)
                            for line in base_lines]
        for _ in range(32):
            if cls._geometry_bytes({
                "type": kind,
                "coordinates": (simplified_lines[0] if kind == "LineString"
                                else simplified_lines),
            }) <= cls.MAX_FILTER_GEOMETRY_BYTES:
                break
            tolerance *= 2
            simplified_lines = [cls._simplify_line(line, tolerance)
                                for line in base_lines]

        result = {
            "type": kind,
            "coordinates": (simplified_lines[0] if kind == "LineString"
                            else simplified_lines),
        }

        stride = 2
        while cls._geometry_bytes(result) > cls.MAX_FILTER_GEOMETRY_BYTES:
            simplified_lines = [
                line[::stride][:-1] +
                    [line[-1]] if len(line) > 2 else list(line)
                for line in lines
            ]
            result["coordinates"] = (simplified_lines[0] if kind == "LineString"
                                     else simplified_lines)
            stride *= 2
            if stride > max((len(line) for line in lines), default=0) * 2:
                raise ValueError(
                    "Route geometry cannot fit Geoapify's filter limit.")
        return result

    def __init__(self):
        self.api_key = settings.GEOAPIFY_API_KEY

        if not self.api_key:
            raise ProviderConfigurationError(
                "GEOAPIFY_API_KEY is not configured.")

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
            raise ExternalProviderError(
                "OpenRouteService returned unsupported route geometry."
            )

        coordinates = route_geometry.get("coordinates", [])

        if not coordinates:
            raise ExternalProviderError(
                "OpenRouteService returned route geometry without coordinates.")

        if not 0 < buffer_meters <= 100_000:
            raise ValueError("Invalid route search buffer.")

        if not 1 <= limit <= 500:
            raise ValueError("Limit must be between 1 and 500.")

        payload = {
            "categories": [self.FUEL_CATEGORY],
            "filter": {
                "type": "polyline",
                "geometry": self._simplify_geometry(route_geometry),
                "buffer": buffer_meters,
            },
            "limit": limit,
            "lang": "en",
        }

        try:
            response = self.session.post(
                self.BASE_URL,
                params={"apiKey": self.api_key},
                json=payload,
                timeout=30,
            )
        except requests.RequestException as exc:
            raise ExternalProviderError(
                "Geoapify Places request failed.") from exc

        if not response.ok:
            raise ExternalProviderError(
                f"Geoapify Places returned HTTP {response.status_code}.")

        try:
            data = response.json()
        except ValueError as exc:
            raise ExternalProviderError(
                "Geoapify Places returned invalid JSON.") from exc

        if (not isinstance(data, dict)
                or data.get("type") != "FeatureCollection"
                or not isinstance(data.get("features"), list)):
            raise ExternalProviderError(
                "Geoapify Places returned an unexpected response.")

        return data["features"]
