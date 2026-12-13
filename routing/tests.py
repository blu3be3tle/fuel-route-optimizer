
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, override_settings

from routing.services.route_client import OpenRouteServiceClient


class OpenRouteServiceClientTests(SimpleTestCase):

    @override_settings(ORS_API_KEY="test-api-key")
    def setUp(self):
        self.client = OpenRouteServiceClient()

    @override_settings(ORS_API_KEY="test-api-key")
    def test_successful_route_response(self):
        mock_response = Mock()
        mock_response.ok = True
        mock_response.json.return_value = {
            "features": [
                {
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [
                            [-74.006, 40.7128],
                            [-71.0589, 42.3601],
                        ],
                    },
                    "properties": {
                        "summary": {
                            "distance": 343800,
                            "duration": 15000,
                        },
                    },
                }
            ]
        }

        with patch.object(
            self.client.session,
            "post",
            return_value=mock_response,
        ) as mock_post:
            result = self.client.get_route(
                (-74.006, 40.7128),
                (-71.0589, 42.3601),
            )

        self.assertEqual(result["distance_meters"], 343800)
        self.assertEqual(result["duration_seconds"], 15000)
        self.assertEqual(result["geometry"]["type"], "LineString")

        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(
            payload["coordinates"],
            [[-74.006, 40.7128], [-71.0589, 42.3601]],
        )

    @override_settings(ORS_API_KEY="")
    def test_missing_api_key_raises_error(self):
        with self.assertRaises(ValueError):
            OpenRouteServiceClient()

    def test_http_error_raises_runtime_error(self):
        mock_response = Mock()
        mock_response.ok = False
        mock_response.status_code = 500
        mock_response.text = "Server error"

        with patch.object(
            self.client.session,
            "post",
            return_value=mock_response,
        ):
            with self.assertRaises(RuntimeError):
                self.client.get_route((0, 0), (1, 1))

    def test_empty_route_response_raises_error(self):
        mock_response = Mock()
        mock_response.ok = True
        mock_response.json.return_value = {"features": []}

        with patch.object(
            self.client.session,
            "post",
            return_value=mock_response,
        ):
            with self.assertRaises(ValueError):
                self.client.get_route((0, 0), (1, 1))

    def test_missing_response_fields_raise_error(self):
        mock_response = Mock()
        mock_response.ok = True
        mock_response.json.return_value = {
            "features": [{"geometry": {}}]
        }

        with patch.object(
            self.client.session,
            "post",
            return_value=mock_response,
        ):
            with self.assertRaises(KeyError):
                self.client.get_route((0, 0), (1, 1))
