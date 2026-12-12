
import time

from django.core.management.base import BaseCommand
from django.utils import timezone

from stations.models import FuelStation
from stations.services.geocoding import GeoapifyClient


class Command(BaseCommand):
    help = "Geocode fuel stations using Geoapify."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=100,
        )

        parser.add_argument(
            "--delay",
            type=float,
            default=0.25,
        )

    def handle(self, *args, **options):
        client = GeoapifyClient()

        limit = options["limit"]
        delay = options["delay"]

        stations = FuelStation.objects.filter(
            latitude__isnull=True,
            longitude__isnull=True,
        ).order_by("opis_id")[:limit]

        total = len(stations)

        self.stdout.write(f"Processing {total} stations...")

        success = 0
        failed = 0

        for index, station in enumerate(stations, start=1):
            try:
                result = client.geocode_station(station)

                if not result:
                    failed += 1
                    self.stdout.write(
                        self.style.WARNING(
                            f"[{index}/{total}] No reliable match: "
                            f"{station.name}"
                        )
                    )
                    continue

                latitude = result["latitude"]
                longitude = result["longitude"]

                if latitude is None or longitude is None:
                    failed += 1
                    continue

                station.latitude = latitude
                station.longitude = longitude
                station.geocoding_provider = result["provider"]
                station.geocoding_confidence = result["confidence"]
                station.matched_address = result["matched_address"]
                station.geocoded_at = timezone.now()

                station.save(update_fields=[
                    "latitude",
                    "longitude",
                    "geocoding_provider",
                    "geocoding_confidence",
                    "matched_address",
                    "geocoded_at",
                    "updated_at",
                ])

                success += 1

                self.stdout.write(
                    f"[{index}/{total}] Geocoded: {station.name}"
                )

            except Exception as exc:
                failed += 1
                self.stderr.write(
                    f"[{index}/{total}] Failed for "
                    f"{station.opis_id}: {exc}"
                )

            time.sleep(delay)

        self.stdout.write(self.style.SUCCESS(
            f"Completed. Success: {success}, Failed: {failed}"
        ))
