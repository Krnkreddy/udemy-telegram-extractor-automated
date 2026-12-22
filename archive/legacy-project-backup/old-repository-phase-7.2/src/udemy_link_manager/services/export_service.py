"""
udemy_link_manager/services/export_service.py — URL export service
==================================================================

Exports filtered subsets of links (Remaining, Opened, Failed, Skipped, etc.)
to plain text or CSV files chosen by the user.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import List

from udemy_link_manager.models import LinkItem


class ExportService:
    """Handles exporting link items to plain text (.txt) and CSV files."""

    @staticmethod
    def export_to_txt(items: List[LinkItem], output_path: Path) -> int:
        """
        Export original URLs one per line to a text file.

        Returns:
            Number of URLs written.
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [item.original_url for item in items if item.original_url.strip()]
        with output_path.open("w", encoding="utf-8") as f:
            for line in lines:
                f.write(line + "\n")
        return len(lines)

    @staticmethod
    def export_to_csv(items: List[LinkItem], output_path: Path) -> int:
        """
        Export link items with full metadata to a CSV file.

        Returns:
            Number of items written.
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "Index",
            "Course Name",
            "URL",
            "Status",
            "Coupon Code",
            "First Opened At",
            "Last Opened At",
            "Source",
            "Error",
        ]

        with output_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for item in items:
                writer.writerow({
                    "Index": item.index,
                    "Course Name": item.display_name,
                    "URL": item.original_url,
                    "Status": item.status.value,
                    "Coupon Code": item.coupon_code or "",
                    "First Opened At": item.first_opened_at or "",
                    "Last Opened At": item.last_opened_at or "",
                    "Source": item.source,
                    "Error": item.error_message or "",
                })
        return len(items)
