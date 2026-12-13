"""
Fuel Price CSV Importer.

Imports the OPIS fuel price CSV, geocodes stations, and stores in database.
Handles duplicates, data validation, and progress reporting.
"""
import csv
import logging
from pathlib import Path
from decimal import Decimal, InvalidOperation
from typing import Dict, Any, Optional

from django.db import transaction
from django.utils import timezone

from routes.models import FuelStation
from routes.services.geocoding import geocoding_service, GeocodeResult

logger = logging.getLogger(__name__)


class FuelPriceImporter:
    """
    Imports fuel price data from CSV file.

    Features:
    - Handles duplicate OPIS IDs (keeps first/cheapest)
    - Validates price data
    - Batch geocodes stations with rate limiting
    - Progress reporting
    - Resume capability (skips already imported)
    """

    REQUIRED_FIELDS = [
        'OPIS Truckstop ID',
        'Truckstop Name',
        'Address',
        'City',
        'State',
        'Retail Price'
    ]

    def __init__(self, csv_path: str):
        self.csv_path = Path(csv_path)
        self.stats = {
            'total_rows': 0,
            'imported': 0,
            'updated': 0,
            'skipped': 0,
            'errors': 0,
            'geocoded': 0,
            'geocode_failed': 0,
        }

    def import_csv(self, geocode: bool = True, limit: Optional[int] = None) -> Dict[str, int]:
        """
        Main import method.

        Args:
            geocode: Whether to geocode stations (slower but needed for routing)
            limit: Optional limit on number of rows to process (for testing)

        Returns:
            Statistics dictionary
        """
        logger.info(f"Starting import from {self.csv_path}")

        if not self.csv_path.exists():
            raise FileNotFoundError(f"CSV file not found: {self.csv_path}")

        with open(self.csv_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)

            for i, row in enumerate(reader):
                if limit and i >= limit:
                    break

                self.stats['total_rows'] += 1

                try:
                    self._process_row(row, geocode)
                except Exception as e:
                    self.stats['errors'] += 1
                    logger.error(f"Error processing row {i+1}: {e}")

                # Progress log every 100 rows
                if (i + 1) % 100 == 0:
                    logger.info(f"Processed {i+1} rows: {self.stats}")

        logger.info(f"Import complete: {self.stats}")
        return self.stats

    def _process_row(self, row: Dict[str, str], geocode: bool):
        """Process a single CSV row."""
        # Validate required fields
        for field in self.REQUIRED_FIELDS:
            if not row.get(field) or not row[field].strip():
                logger.warning(f"Missing required field '{field}' in row: {row}")
                self.stats['errors'] += 1
                return

        # Parse data
        opis_id = int(row['OPIS Truckstop ID'].strip())
        name = row['Truckstop Name'].strip()
        address = row['Address'].strip()
        city = row['City'].strip()
        state = row['State'].strip().upper()
        rack_id = row.get('Rack ID', '').strip()
        retail_price_str = row['Retail Price'].strip()

        # Validate price
        try:
            retail_price = Decimal(retail_price_str)
            if retail_price <= 0 or retail_price > 20:  # Sanity check
                logger.warning(f"Suspicious price ${retail_price} for {name}")
        except (InvalidOperation, ValueError):
            logger.warning(f"Invalid price '{retail_price_str}' for {name}")
            self.stats['errors'] += 1
            return

        # Validate state
        if len(state) != 2:
            logger.warning(f"Invalid state '{state}' for {name}")
            # Don't fail, just log

        # Check for existing station
        existing = FuelStation.objects.filter(opis_id=opis_id).first()

        if existing:
            # Update if price is lower or data is more complete
            if retail_price < existing.retail_price:
                existing.retail_price = retail_price
                existing.name = name
                existing.address = address
                existing.city = city
                existing.state = state
                if rack_id:
                    existing.rack_id = int(rack_id)
                existing.save()
                self.stats['updated'] += 1
                logger.debug(f"Updated station {opis_id}: {name} @ ${retail_price}")
            else:
                self.stats['skipped'] += 1

            # Geocode if needed and requested
            if geocode and not existing.has_coordinates:
                self._geocode_station(existing)
        else:
            # Create new station
            station = FuelStation.objects.create(
                opis_id=opis_id,
                name=name,
                address=address,
                city=city,
                state=state,
                rack_id=int(rack_id) if rack_id else None,
                retail_price=retail_price,
            )
            self.stats['imported'] += 1
            logger.debug(f"Created station {opis_id}: {name} @ ${retail_price}")

            # Geocode if requested
            if geocode:
                self._geocode_station(station)

    def _geocode_station(self, station: FuelStation):
        """Geocode a single station."""
        result = geocoding_service.geocode_station(station)
        if result:
            station.latitude = result.latitude
            station.longitude = result.longitude
            station.geocoded_at = timezone.now()
            station.save(update_fields=['latitude', 'longitude', 'geocoded_at'])
            self.stats['geocoded'] += 1
            logger.info(f"Geocoded: {station.name} ({result.latitude}, {result.longitude})")
        else:
            self.stats['geocode_failed'] += 1
            logger.warning(f"Geocoding failed for: {station.name}")

    def geocode_existing(self, batch_size: int = 100) -> Dict[str, int]:
        """
        Geocode stations that don't have coordinates yet.

        Args:
            batch_size: Number of stations to process per batch

        Returns:
            Updated statistics
        """
        stations = FuelStation.objects.filter(
            latitude__isnull=True
        ).order_by('state', 'city')[:batch_size]

        geocode_stats = {'geocoded': 0, 'failed': 0}

        for station in stations:
            result = geocoding_service.geocode_station(station)
            if result:
                station.latitude = result.latitude
                station.longitude = result.longitude
                station.geocoded_at = timezone.now()
                station.save(update_fields=['latitude', 'longitude', 'geocoded_at'])
                geocode_stats['geocoded'] += 1
            else:
                geocode_stats['failed'] += 1

        logger.info(f"Batch geocoding complete: {geocode_stats}")
        return geocode_stats

    def get_import_stats(self) -> Dict[str, Any]:
        """Get database statistics."""
        total = FuelStation.objects.count()
        geocoded = FuelStation.objects.filter(latitude__isnull=False).count()
        by_state = FuelStation.objects.values('state').annotate(
            count=models.Count('id')
        ).order_by('-count')

        return {
            'total_stations': total,
            'geocoded': geocoded,
            'missing_coords': total - geocoded,
            'by_state': list(by_state),
            'price_range': FuelStation.objects.aggregate(
                min_price=models.Min('retail_price'),
                max_price=models.Max('retail_price'),
                avg_price=models.Avg('retail_price'),
            )
        }


# Import models at bottom
from django.db import models