
import time

from django.core.management.base import BaseCommand
from django.utils import timezone

from stations.models import FuelStation
from stations.services.geocoding import GeoapifyClient


class Command(BaseCommand):
    help = "Geocode fuel stations using Geoapify."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--delay", type=float, default=0.25)

    def handle(self, *args, **options):
        client = GeoapifyClient()

        stations = FuelStation.objects.filter(
            geocoding_status__isnull=True
        ).order_by("opis_id")[:options["limit"]]

        total = len(stations)

        self.stdout.write(f"Processing {total} stations...")

        counts = {
            "verified": 0,
            "review": 0,
            "rejected": 0,
        }

        for index, station in enumerate(stations, start=1):
            try:
                result = client.geocode_station(station)

                station.geocoding_status = result["status"]
                station.geocoding_provider = result["provider"]
                station.geocoding_confidence = result["confidence"]
                station.geocoding_city_confidence = result["city_confidence"]
                station.geocoding_street_confidence = result["street_confidence"]
                station.geocoding_match_type = result["match_type"]
                station.geocoding_result_type = result["result_type"]
                station.matched_address = result["matched_address"]
                station.geocoded_at = timezone.now()

                if result["status"] == "verified":
                    station.latitude = result["latitude"]
                    station.longitude = result["longitude"]
                else:

                    station.latitude = None
                    station.longitude = None

                station.save()

                counts[result["status"]] += 1

                self.stdout.write(
                    f"[{index}/{total}] "
                    f"{result['status'].upper()}: "
                    f"{station.name} | "
                    f"{result['result_type']} | "
                    f"{result['confidence']}"
                )

            except Exception as exc:
                self.stderr.write(
                    f"[{index}/{total}] ERROR "
                    f"{station.opis_id}: {exc}"
                )

            time.sleep(options["delay"])

        self.stdout.write(self.style.SUCCESS(
            f"Finished: {counts}"
        ))
