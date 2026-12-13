"""
Django management command to import fuel prices from CSV.

Usage:
    python manage.py import_fuel_prices                    # Full import with geocoding
    python manage.py import_fuel_prices --no-geocode       # Import without geocoding (faster)
    python manage.py import_fuel_prices --limit 100        # Test with first 100 rows
    python manage.py import_fuel_prices --geocode-only     # Only geocode existing stations
    python manage.py import_fuel_prices --stats            # Show import statistics
"""
import logging

from django.core.management.base import BaseCommand, CommandError

from routes.services.fuel_importer import FuelPriceImporter

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Import fuel prices from CSV file'

    def add_arguments(self, parser):
        parser.add_argument(
            '--csv-path',
            type=str,
            default='fuel-prices-for-be-assessment.csv',
            help='Path to CSV file (relative to project root or absolute)'
        )
        parser.add_argument(
            '--no-geocode',
            action='store_true',
            help='Skip geocoding (much faster, but routing will not work)'
        )
        parser.add_argument(
            '--limit',
            type=int,
            help='Limit number of rows to process (for testing)'
        )
        parser.add_argument(
            '--geocode-only',
            action='store_true',
            help='Only geocode existing stations that lack coordinates'
        )
        parser.add_argument(
            '--batch-size',
            type=int,
            default=100,
            help='Batch size for geocode-only mode'
        )
        parser.add_argument(
            '--stats',
            action='store_true',
            help='Show import statistics and exit'
        )

    def handle(self, *args, **options):
        csv_path = options['csv_path']

        # Resolve path relative to project root if not absolute
        from pathlib import Path
        from django.conf import settings

        csv_file = Path(csv_path)
        if not csv_file.is_absolute():
            csv_file = settings.BASE_DIR / csv_path

        importer = FuelPriceImporter(str(csv_file))

        if options['stats']:
            self.show_stats(importer)
            return

        if options['geocode_only']:
            self.geocode_existing(importer, options['batch_size'])
            return

        # Full import
        self.import_data(importer, options)

    def import_data(self, importer: FuelPriceImporter, options):
        """Run full CSV import."""
        self.stdout.write(self.style.NOTICE(f"Starting import from {importer.csv_path}"))

        if options['no_geocode']:
            self.stdout.write(self.style.WARNING("Geocoding disabled - routing will not work!"))

        stats = importer.import_csv(
            geocode=not options['no_geocode'],
            limit=options['limit']
        )

        self.print_stats(stats)

    def geocode_existing(self, importer: FuelPriceImporter, batch_size: int):
        """Geocode stations missing coordinates."""
        self.stdout.write(self.style.NOTICE(f"Geocoding existing stations (batch size: {batch_size})..."))

        total_geocoded = 0
        total_failed = 0

        while True:
            stats = importer.geocode_existing(batch_size)
            total_geocoded += stats['geocoded']
            total_failed += stats['failed']

            self.stdout.write(
                f"  Batch: geocoded={stats['geocoded']}, failed={stats['failed']}"
            )

            if stats['geocoded'] == 0 and stats['failed'] == 0:
                break  # No more stations to geocode

        self.stdout.write(
            self.style.SUCCESS(
                f"Geocoding complete: {total_geocoded} geocoded, {total_failed} failed"
            )
        )

    def show_stats(self, importer: FuelPriceImporter):
        """Display import statistics."""
        stats = importer.get_import_stats()

        self.stdout.write(self.style.NOTICE("=== Fuel Station Import Statistics ==="))
        self.stdout.write(f"Total stations: {stats['total_stations']}")
        self.stdout.write(f"Geocoded: {stats['geocoded']}")
        self.stdout.write(f"Missing coordinates: {stats['missing_coords']}")

        if stats['price_range']['min_price']:
            self.stdout.write(
                f"Price range: ${stats['price_range']['min_price']:.4f} - "
                f"${stats['price_range']['max_price']:.4f} "
                f"(avg: ${stats['price_range']['avg_price']:.4f})"
            )

        self.stdout.write("\nTop 10 states by station count:")
        for item in stats['by_state'][:10]:
            self.stdout.write(f"  {item['state']}: {item['count']}")

    def print_stats(self, stats: dict):
        """Print import statistics."""
        self.stdout.write(self.style.SUCCESS("\n=== Import Complete ==="))
        self.stdout.write(f"Total rows processed: {stats['total_rows']}")
        self.stdout.write(f"New stations imported: {stats['imported']}")
        self.stdout.write(f"Existing stations updated: {stats['updated']}")
        self.stdout.write(f"Skipped (duplicates): {stats['skipped']}")
        self.stdout.write(f"Errors: {stats['errors']}")
        self.stdout.write(f"Geocoded: {stats['geocoded']}")
        self.stdout.write(f"Geocode failed: {stats['geocode_failed']}")