
import csv
from collections import defaultdict, Counter
from decimal import Decimal
from pathlib import Path
from statistics import median

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from stations.models import FuelStation


US_STATE_CODES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL",
    "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA",
    "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE",
    "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK",
    "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT",
    "VA", "WA", "WV", "WI", "WY",
}


class Command(BaseCommand):
    help = "Import and normalize fuel station data from the assessment CSV."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            type=str,
            default="data/fuel-prices-for-be-assessment.csv",
            help="Path to the source CSV file.",
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Delete existing stations before importing.",
        )

    def handle(self, *args, **options):
        file_path = Path(options["file"])

        if not file_path.is_absolute():
            file_path = Path.cwd() / file_path

        if not file_path.exists():
            raise CommandError(f"CSV file not found: {file_path}")

        stations, stats = self.load_and_normalize(file_path)

        if options["clear"]:
            FuelStation.objects.all().delete()

        objects = [
            FuelStation(
                opis_id=station["opis_id"],
                name=station["name"],
                address=station["address"],
                city=station["city"],
                state=station["state"],
                rack_id=station["rack_id"],
                retail_price=station["retail_price"],
                min_observed_price=station["min_price"],
                max_observed_price=station["max_price"],
                price_observations=station["observations"],
            )
            for station in stations
        ]

        with transaction.atomic():
            FuelStation.objects.bulk_create(
                objects,
                update_conflicts=True,
                unique_fields=["opis_id"],
                update_fields=[
                    "name",
                    "address",
                    "city",
                    "state",
                    "rack_id",
                    "retail_price",
                    "min_observed_price",
                    "max_observed_price",
                    "price_observations",
                    "updated_at",
                ],
                batch_size=1000,
            )

        self.stdout.write(self.style.SUCCESS(
            f"Successfully imported {len(objects)} fuel stations."
        ))

        self.stdout.write(f"Exact duplicate rows removed: {stats['duplicates']}")
        self.stdout.write(f"Non-US rows skipped: {stats['non_us']}")
        self.stdout.write(f"Distinct US station IDs: {len(objects)}")
        self.stdout.write(
            f"Stations with multiple price observations: "
            f"{stats['multiple_prices']}"
        )

    def load_and_normalize(self, file_path):
        grouped = defaultdict(list)
        seen_rows = set()

        stats = {
            "duplicates": 0,
            "non_us": 0,
            "multiple_prices": 0,
        }

        required_columns = {
            "OPIS Truckstop ID",
            "Truckstop Name",
            "Address",
            "City",
            "State",
            "Rack ID",
            "Retail Price",
        }

        with file_path.open("r", encoding="utf-8-sig", newline="") as csv_file:
            reader = csv.DictReader(csv_file)

            if not required_columns.issubset(set(reader.fieldnames or [])):
                raise CommandError(
                    "CSV is missing one or more required columns."
                )

            for line_number, row in enumerate(reader, start=2):
                # Remove exact duplicate records.
                fingerprint = tuple(
                    (key, (value or "").strip())
                    for key, value in sorted(row.items())
                )

                if fingerprint in seen_rows:
                    stats["duplicates"] += 1
                    continue

                seen_rows.add(fingerprint)

                state = row["State"].strip().upper()

                if state not in US_STATE_CODES:
                    stats["non_us"] += 1
                    continue

                try:
                    opis_id = int(row["OPIS Truckstop ID"])
                    rack_id = int(row["Rack ID"]) if row["Rack ID"].strip() else None
                    price = Decimal(row["Retail Price"].strip())
                except (ValueError, ArithmeticError) as exc:
                    raise CommandError(
                        f"Invalid numeric value at CSV line {line_number}: {exc}"
                    )

                if price <= 0:
                    raise CommandError(
                        f"Non-positive fuel price at CSV line {line_number}."
                    )

                grouped[opis_id].append({
                    "name": row["Truckstop Name"].strip(),
                    "address": row["Address"].strip(),
                    "city": row["City"].strip(),
                    "state": state,
                    "rack_id": rack_id,
                    "price": price,
                })

        normalized = []

        for opis_id, records in grouped.items():
            prices = [record["price"] for record in records]

            location_counts = Counter(
                (
                    r["name"],
                    r["address"],
                    r["city"],
                    r["state"],
                    r["rack_id"],
                )
                for r in records
            )

            best_location = sorted(
                location_counts.items(),
                key=lambda item: (-item[1], item[0]),
            )[0][0]

            name, address, city, state, rack_id = best_location

            if len(set(prices)) > 1:
                stats["multiple_prices"] += 1

            normalized.append({
                "opis_id": opis_id,
                "name": name,
                "address": address,
                "city": city,
                "state": state,
                "rack_id": rack_id,
                "retail_price": Decimal(str(median(prices))).quantize(
                    Decimal("0.0001")
                ),
                "min_price": min(prices),
                "max_price": max(prices),
                "observations": len(prices),
            })

        return normalized, stats
