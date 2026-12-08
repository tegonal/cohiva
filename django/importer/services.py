"""
Business logic for processing Excel imports.
"""

import datetime
import logging

import openpyxl
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext_lazy as _

from .models import ImportJob, ImportRecord

logger = logging.getLogger(__name__)


class ExcelImporter:
    """Service class for processing Excel file imports."""

    def __init__(self, import_job: ImportJob):
        """
        Initialize the importer with an ImportJob.

        Args:
            import_job: The ImportJob instance to process
        """
        self.import_job = import_job
        self.workbook = None

    def process(self) -> dict:
        """
        Process the import job.

        Returns:
            dictionary with processing results
        """
        try:
            self.import_job.status = "processing"
            self.import_job.save()

            # Load the Excel file
            self._load_workbook()

            results = {
                "total_rows": 0,
                "success_count": 0,
                "error_count": 0,
                "errors": [],
            }
            for worksheet_name in self.workbook.sheetnames:
                # Extract data from the worksheet
                data = self._extract_data(self.workbook[worksheet_name])
                # Process each row
                if len(self.workbook.sheetnames) == 1:
                    sheet_results = self._process_rows(data, None)
                else:
                    sheet_results = self._process_rows(data, worksheet_name)
                results["total_rows"] += sheet_results["total_rows"]
                results["success_count"] += sheet_results["success_count"]
                results["error_count"] += sheet_results["error_count"]
                results["errors"].extend(sheet_results["errors"])

            # Update job status
            self.import_job.status = "completed"
            self.import_job.records_imported = results["success_count"]
            self.import_job.result_data = results
            self.import_job.save()

            logger.info(
                f"Import job {self.import_job.id} completed successfully. "
                f"Imported {results['success_count']} records."
            )

            return results

        except Exception as e:
            logger.exception(f"Error processing import job {self.import_job.id}")
            self.import_job.status = "failed"
            self.import_job.error_message = str(e)
            self.import_job.save()
            raise

    def _load_workbook(self):
        """Load the Excel workbook."""
        try:
            self.workbook = openpyxl.load_workbook(
                self.import_job.file.path, read_only=True, data_only=True
            )
        except Exception as e:
            raise ValidationError(f"Failed to load Excel file: {str(e)}")

    @staticmethod
    def _extract_data(worksheet) -> list[dict]:
        """
        Extract data from the worksheet.

        Returns:
            List of dictionaries, each representing a row
        """
        data = []
        rows = list(worksheet.iter_rows(values_only=True))

        if not rows:
            raise ValidationError("The Excel file is empty")

        # Assume first row is header
        headers = rows[0]
        if not headers:
            raise ValidationError("The Excel file has no headers")

        # Process data rows
        for row_idx, row in enumerate(rows[1:], start=2):
            row_data = {}
            for header, value in zip(headers, row, strict=False):
                if header:  # Skip columns without headers
                    row_data[str(header).strip()] = value
            if any(row_data.values()):  # Skip completely empty rows
                row_data["_row_number"] = row_idx
                data.append(row_data)

        return data

    def _process_rows(self, data: list[dict], sheet_name: str | None = None) -> dict:
        """
        Process extracted rows.

        Args:
            data: List of row dictionaries to process

        Returns:
            dictionary with processing statistics
        """
        results = {
            "total_rows": len(data),
            "success_count": 0,
            "error_count": 0,
            "errors": [],
        }

        for row_data in data:
            row_number = row_data.pop("_row_number")
            serialized_row_data = self._serialize(row_data)
            try:
                with transaction.atomic():
                    # Process the row (customize this based on your needs)
                    if not self.import_job.override_existing:
                        # check for existing records
                        self._has_existing(row_data, sheet_name)

                    self._process_single_row(row_data, sheet_name)

                    # Import executed and record success
                    ImportRecord.objects.create(
                        job=self.import_job,
                        row_number=row_number,
                        sheet_name=sheet_name or "",
                        data=serialized_row_data,
                        success=True,
                    )
                    results["success_count"] += 1

            except Exception as e:
                logger.warning(
                    f"Error processing row {row_number} in job {self.import_job.id}: {str(e)}"
                )
                # Record error
                ImportRecord.objects.create(
                    job=self.import_job,
                    row_number=row_number,
                    sheet_name=sheet_name or "",
                    data=serialized_row_data,
                    error_message=str(e),
                    success=False,
                )
                results["error_count"] += 1
                results["errors"].append(
                    {
                        "row": row_number,
                        "sheet": sheet_name,
                        "error": str(e),
                        "data": serialized_row_data,
                    }
                )

        return results

    @staticmethod
    def _serialize(row_data: dict) -> dict:
        """Serialize row dictionary values for logging."""
        serialized = {}
        for key, value in row_data.items():
            if isinstance(value, datetime.date | datetime.datetime):
                # datetime objects are not JSON serializable
                serialized[key] = value.isoformat()
            else:
                serialized[key] = value
        return serialized

    def _has_existing(self, row_data: dict, sheet_name: str | None = None):
        """
        Check if a record already exists based on the row data.

        Override this method in subclasses to implement specific existence checks.

        Args:
            row_data: dictionary containing the row data
        Raises:
            ValidationError: If a record already exists
        """
        # Default implementation: no existence check

    def _process_single_row(self, row_data: dict, sheet_name: str | None = None):
        """
        Process a single row of data.

        Override this method in subclasses to implement specific business logic.

        Args:
            row_data: dictionary containing the row data

        Raises:
            ValidationError: If the row data is invalid
        """
        # Default implementation: just validate that row has some data
        if not row_data:
            raise ValidationError(str(_("Zeile hat keine Daten")))

        # Add your custom processing logic here
        # For example:
        # - Create or update database records
        # - Validate data
        # - Call external APIs
        # etc.

        logger.debug(f"Processing row data: {row_data}")


def process_import_job(import_job_id: int, importer_class=None) -> dict:
    """
    Process an import job by ID.

    This function can be called from views or as a Celery task.

    Args:
        import_job_id: ID of the ImportJob to process
        importer_class: Optional importer class to use (defaults to auto-detect based on import_type)

    Returns:
        dictionary with processing results
    """
    import_job = ImportJob.objects.get(id=import_job_id)

    if importer_class is None:
        # Auto-detect importer based on import_type
        if import_job.import_type == "member_address_it_wgn":
            from .importer_member_address_it_wgn import ImporterMemberAddressITWGN

            importer_class = ImporterMemberAddressITWGN
        elif import_job.import_type == "tenant_property_it_wgn":
            from .importer_tenant_property_it_wgn import ImporterTenantPropertyITWGN

            importer_class = ImporterTenantPropertyITWGN
        elif import_job.import_type == "member_address_shares_vfn":
            from .importer_member_address_shares_vfn import ImporterMemberAddressSharesVFN

            importer_class = ImporterMemberAddressSharesVFN
        elif import_job.import_type == "tenant_property_vfn":
            from .importer_tenant_property_vfn import ImporterTenantPropertyVFN

            importer_class = ImporterTenantPropertyVFN
        elif import_job.import_type == "property_shares_vfn":
            from .importer_property_shares_vfn import ImporterPropertySharesVFN

            importer_class = ImporterPropertySharesVFN
        else:
            # Default fallback
            importer_class = ExcelImporter

    importer = importer_class(import_job)
    return importer.process()
