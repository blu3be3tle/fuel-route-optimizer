import time

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from stations.models import FuelStation
from stations.services.geocoding import GeoapifyClient, normalize_name


class Command(BaseCommand):
    help = "Geocode selected fuel stations into review status (never verified)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--state", action="append", dest="states", default=[],
            help="State abbreviation to include; repeat for multiple states.",
        )
        parser.add_argument("--city", help="Restrict candidates to this city.")
        parser.add_argument("--address-contains",
                            help="Restrict by address text.")
        parser.add_argument("--name-contains",
                            help="Restrict by station name.")
        parser.add_argument("--limit", type=int, default=100,
                            help="Maximum total records considered (default: 100).")
        parser.add_argument("--batch-size", type=int, default=25,
                            help="Records processed per progress batch (default: 25).")
        parser.add_argument("--delay", type=float, default=1.0,
                            help="Seconds between API calls (default: 1.0).")
        parser.add_argument("--execute", action="store_true",
                            help="Make API calls; without this flag the command is a dry run.")
        parser.add_argument("--retry-rejected", action="store_true",
                            help="Retry cached rejected results with the current query strategy.")

    def handle(self, *args, **options):
        states = list(dict.fromkeys(
            state.strip().upper() for state in options["states"] if state.strip()
        ))
        if not states:
            raise CommandError("Select at least one state with --state.")
        if options["limit"] <= 0 or options["batch_size"] <= 0:
            raise CommandError("--limit and --batch-size must be positive.")
        if options["delay"] < 0:
            raise CommandError("--delay cannot be negative.")

        candidates_by_state = {}
        for state in states:
            candidates = FuelStation.objects.filter(state=state)
            if options["retry_rejected"]:
                candidates = candidates.filter(
                    geocoding_status="rejected",
                    latitude__isnull=True,
                    longitude__isnull=True,
                )
            else:
                candidates = candidates.filter(
                    geocoded_at__isnull=True,
                    latitude__isnull=True,
                    longitude__isnull=True,
                )
            if options["city"]:
                candidates = candidates.filter(
                    city__iexact=options["city"].strip())
            if options["address_contains"]:
                candidates = candidates.filter(
                    address__icontains=options["address_contains"].strip()
                )
            if options["name_contains"]:
                candidates = candidates.filter(
                    name__icontains=options["name_contains"].strip()
                )

            candidates = [
                station for station in candidates.order_by("city", "opis_id")
                if normalize_name(station.name)
            ]

            candidates.sort(key=lambda station: (
                not bool(station.address and station.address.strip()),
                station.city, station.opis_id,
            ))
            candidates_by_state[state] = candidates

        candidates = []
        offset = 0
        while len(candidates) < options["limit"]:
            added = False
            for state in states:
                if offset < len(candidates_by_state[state]):
                    candidates.append(candidates_by_state[state][offset])
                    added = True
                    if len(candidates) == options["limit"]:
                        break
            if not added:
                break
            offset += 1

        total = len(candidates)
        selected_by_state = {state: 0 for state in states}
        for station in candidates:
            selected_by_state[station.state] += 1
        eligible_by_state = {
            state: len(state_candidates)
            for state, state_candidates in candidates_by_state.items()
        }
        self.stdout.write(
            "Eligible before global limit: "
            + ", ".join(f"{state}={eligible_by_state[state]}" for state in states)
        )
        self.stdout.write(
            "Selected by state: "
            + ", ".join(f"{state}={selected_by_state[state]}" for state in states)
            + f" (total={total}) "
            f"(API calls: {'up to ' + str(total) if options['execute'] else '0; dry run'})."
        )
        if not total:
            return

        for index, station in enumerate(candidates, start=1):
            self.stdout.write(
                f"[{index}/{total}] {station.opis_id} | {station.name} | "
                f"{station.address or '[no address]'} | {station.city}, {station.state}"
            )

        if not options["execute"]:
            self.stdout.write(self.style.WARNING(
                "Dry run only. Add --execute to geocode these candidates."
            ))
            return

        client = GeoapifyClient()
        summary = {"review_with_coordinates": 0, "ambiguous": 0,
                   "rejected_cached": 0, "api_errors": 0,
                   "rejection_reasons": {}}
        batches = (total + options["batch_size"] - 1) // options["batch_size"]

        for batch_index in range(batches):
            batch_start = batch_index * options["batch_size"]
            batch = candidates[batch_start:batch_start + options["batch_size"]]
            self.stdout.write(f"Batch {batch_index + 1}/{batches}...")
            for station in batch:
                try:
                    result = client.geocode_station(station)
                except Exception as exc:

                    summary["api_errors"] += 1
                    self.stderr.write(f"API ERROR {station.opis_id}: {exc}")
                    continue

                station.geocoding_status = result["status"]
                station.geocoding_rejection_reason = result.get("reason")
                station.geocoding_matched_name = result.get("matched_name")
                station.geocoding_candidates = result.get("candidates", [])
                station.geocoding_provider = result.get("provider", "geoapify")
                station.geocoding_confidence = result.get("confidence")
                station.geocoding_city_confidence = result.get(
                    "city_confidence")
                station.geocoding_street_confidence = result.get(
                    "street_confidence")
                station.geocoding_match_type = result.get("match_type")
                station.geocoding_result_type = result.get("result_type")
                station.matched_address = result.get("matched_address")
                station.geocoded_at = timezone.now()

                latitude = result.get("latitude")
                longitude = result.get("longitude")
                valid_location = (
                    latitude is not None and longitude is not None
                    and -90 <= latitude <= 90 and -180 <= longitude <= 180
                )
                if (result["status"] == "review" and valid_location
                        and not result.get("ambiguous")):
                    station.latitude = latitude
                    station.longitude = longitude
                    summary["review_with_coordinates"] += 1
                else:
                    station.latitude = None
                    station.longitude = None
                    if result.get("ambiguous"):
                        summary["ambiguous"] += 1
                    else:
                        summary["rejected_cached"] += 1
                    reason = result.get("reason") or "unspecified"
                    reasons = summary["rejection_reasons"]
                    reasons[reason] = reasons.get(reason, 0) + 1

                station.save(update_fields=[
                    "latitude", "longitude", "geocoding_status",
                    "geocoding_rejection_reason", "geocoding_matched_name",
                    "geocoding_candidates", "geocoding_provider",
                    "geocoding_confidence", "geocoding_city_confidence",
                    "geocoding_street_confidence", "geocoding_match_type",
                    "geocoding_result_type", "matched_address", "geocoded_at",
                    "updated_at",
                ])
                reason_text = f" (reason={result['reason']})" if result.get(
                    "reason") else ""
                self.stdout.write(
                    f"{station.opis_id}: {station.geocoding_status.upper()}{reason_text}"
                )
                if options["delay"]:
                    time.sleep(options["delay"])

        self.stdout.write(self.style.SUCCESS(f"Finished: {summary}"))
