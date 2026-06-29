from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from .google_sheets import SheetClient
from .scanner import normalize_code


@dataclass
class ScanResult:
    status: str
    code: str
    product: Optional[str] = None
    sale_number: Optional[int] = None
    sheet: Optional[str] = None
    rolled_over: bool = False
    message: str = ""


class ScanSession:
    """Tracks the active sheet and sale counter while scanning."""

    def __init__(self, client: SheetClient, starting_sheet: str) -> None:
        self.client = client
        self.current_sheet = starting_sheet
        self.max_per_sheet = client.max_per_sheet
        self.barcode_map: Dict[str, str] = client.get_barcode_map()
        self.current_sale = client.get_max_sale_number(starting_sheet)

    def refresh_barcode_map(self) -> None:
        """Re-read the Barcodes tab (e.g. after generating new codes)."""
        self.barcode_map = self.client.get_barcode_map()

    def set_sheet(self, title: str) -> None:
        """Switch the active sheet and resync the sale counter from it."""
        self.current_sheet = title
        self.current_sale = self.client.get_max_sale_number(title)

    def handle_scan(self, raw_code: str) -> ScanResult:
        """Process a single scanned/typed code (convenience wrapper)."""
        return self.process_codes([raw_code])[0]

    def process_codes(self, raw_codes: List[str]) -> List[ScanResult]:
        """Process a batch of codes, coalescing consecutive sales on the same
        sheet into a single write call to conserve the Sheets write quota.

        Returns one :class:`ScanResult` per input code, in order.
        """
        results: List[ScanResult] = []
        pending: List[str] = []
        pending_start: Optional[int] = None
        all_full = False

        def flush() -> None:
            nonlocal pending, pending_start
            if pending:
                self.client.append_sales_range(
                    self.current_sheet, pending_start, pending)
                pending = []
                pending_start = None

        for raw in raw_codes:
            code = normalize_code(raw)
            if not code:
                results.append(ScanResult(status="unknown", code=code,
                                          message="Empty scan ignored."))
                continue

            product = self.barcode_map.get(code)
            if product is None:
                results.append(ScanResult(
                    status="unknown", code=code,
                    message=f"Barcode '{code}' is not in the Barcodes tab."))
                continue

            if all_full:
                results.append(ScanResult(
                    status="full", code=code, product=product,
                    sheet=self.current_sheet,
                    message="All sheets are full. Add more day sheets."))
                continue

            rolled = False
            next_sale = self.current_sale + 1

            # Skip over any full sheets (the starting sheet and any already-full
            # tabs to its right) until we find one with room, or run out.
            while next_sale > self.max_per_sheet:
                flush()
                next_title = self.client.next_worksheet_title(self.current_sheet)
                if next_title is None:
                    all_full = True
                    results.append(ScanResult(
                        status="full", code=code, product=product,
                        sheet=self.current_sheet,
                        message=(
                            f"'{self.current_sheet}' is full and there is no "
                            f"next tab. Add more day sheets to continue."),
                    ))
                    break
                self.current_sheet = next_title
                self.current_sale = self.client.get_max_sale_number(next_title)
                next_sale = self.current_sale + 1
                rolled = True

            if all_full:
                continue

            if pending_start is None:
                pending_start = next_sale
            pending.append(product)
            self.current_sale = next_sale

            results.append(ScanResult(
                status="ok", code=code, product=product,
                sale_number=next_sale, sheet=self.current_sheet,
                rolled_over=rolled,
                message=f"#{next_sale}  {product}"
                        + (f"  (rolled to {self.current_sheet})" if rolled else ""),
            ))

        flush()
        return results