from __future__ import annotations

import os
import time
from typing import Callable, Dict, List, Optional, Tuple

import gspread
from gspread.exceptions import APIError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from . import config


def _with_retry(func: Callable, *args, attempts: int = 5, base_delay: float = 1.0,
                **kwargs):
    """Call ``func`` with exponential backoff on transient 429 (rate-limit) errors."""
    delay = base_delay
    for attempt in range(attempts):
        try:
            return func(*args, **kwargs)
        except APIError as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status == 429 and attempt < attempts - 1:
                time.sleep(delay)
                delay = min(delay * 2, 30.0)
                continue
            raise

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


class SheetsError(Exception):
    """Raised for user-facing Google Sheets problems."""


def _load_credentials() -> Credentials:
    """Return valid OAuth credentials, running the browser flow if needed."""
    creds: Optional[Credentials] = None

    if os.path.exists(config.TOKEN_PATH):
        try:
            creds = Credentials.from_authorized_user_file(config.TOKEN_PATH, SCOPES)
        except (ValueError, OSError):
            creds = None

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save_token(creds)
            return creds
        except Exception:
            creds = None

    if not os.path.exists(config.CREDENTIALS_PATH):
        raise SheetsError(
            "Missing credentials.json. Follow the README to create a Google "
            "OAuth client and save it as credentials.json in the project folder."
        )

    flow = InstalledAppFlow.from_client_secrets_file(config.CREDENTIALS_PATH, SCOPES)
    creds = flow.run_local_server(port=0)
    _save_token(creds)
    return creds


def _save_token(creds: Credentials) -> None:
    with open(config.TOKEN_PATH, "w", encoding="utf-8") as fh:
        fh.write(creds.to_json())


class SheetClient:
    """Thin wrapper around a gspread spreadsheet for this app's operations."""

    def __init__(self, spreadsheet_url: str, barcodes_tab: str = "Barcodes",
                 max_per_sheet: int = 300) -> None:
        if not spreadsheet_url:
            raise SheetsError("No spreadsheet URL configured.")
        self.barcodes_tab_name = barcodes_tab
        self.max_per_sheet = max_per_sheet

        creds = _load_credentials()
        self._gc = gspread.authorize(creds)
        try:
            self.spreadsheet = self._gc.open_by_url(spreadsheet_url)
        except Exception as exc:
            raise SheetsError(
                f"Could not open spreadsheet. Check the URL and that your "
                f"Google account has access.\n\n{exc}"
            ) from exc

        self._ws_cache: Dict[str, "gspread.Worksheet"] = {}
        self._titles_cache: Optional[List[str]] = None

        self._min_write_interval = 1.1
        self._last_write_ts = 0.0

    def _throttle_write(self) -> None:
        elapsed = time.time() - self._last_write_ts
        wait = self._min_write_interval - elapsed
        if wait > 0:
            time.sleep(wait)
        self._last_write_ts = time.time()

    def refresh(self) -> None:
        """Clear cached worksheet objects/titles (call if tabs change)."""
        self._ws_cache.clear()
        self._titles_cache = None

    def list_worksheet_titles(self) -> List[str]:
        """All worksheet tab titles in left-to-right order (cached)."""
        if self._titles_cache is None:
            worksheets = _with_retry(self.spreadsheet.worksheets)
            self._titles_cache = [ws.title for ws in worksheets]

            for ws in worksheets:
                self._ws_cache[ws.title] = ws
        return list(self._titles_cache)

    def list_day_sheet_titles(self) -> List[str]:
        """Worksheet titles excluding the Barcodes tab."""
        return [
            t for t in self.list_worksheet_titles()
            if t != self.barcodes_tab_name
        ]

    def get_worksheet(self, title: str):
        """Return a cached Worksheet, fetching metadata only on a cache miss."""
        ws = self._ws_cache.get(title)
        if ws is not None:
            return ws
        try:
            ws = _with_retry(self.spreadsheet.worksheet, title)
        except gspread.WorksheetNotFound as exc:
            raise SheetsError(f"Sheet '{title}' was not found.") from exc
        self._ws_cache[title] = ws
        return ws

    def next_worksheet_title(self, current_title: str) -> Optional[str]:
        """Title of the next tab to the right, or None if there is none."""
        titles = self.list_worksheet_titles()
        try:
            idx = titles.index(current_title)
        except ValueError:
            return None

        for nxt in titles[idx + 1:]:
            if nxt != self.barcodes_tab_name:
                return nxt
        return None

    def get_barcode_map(self) -> Dict[str, str]:
        """Return ``{barcode: product_name}`` from the Barcodes tab.

        Skips the header row and ignores blank rows. Barcode keys are stored as
        trimmed strings so scanner input matches reliably.
        """
        ws = self.get_worksheet(self.barcodes_tab_name)
        values = _with_retry(ws.get_all_values)
        mapping: Dict[str, str] = {}
        for row in values[1:]:
            if not row:
                continue
            code = (row[0] if len(row) > 0 else "").strip()
            name = (row[1] if len(row) > 1 else "").strip()
            if code:
                mapping[code] = name
        return mapping

    def existing_barcodes(self) -> set:
        """Set of barcode strings already present (for uniqueness checks)."""
        return set(self.get_barcode_map().keys())

    def append_barcode_rows(self, rows: List[Tuple[str, str]]) -> None:
        """Append ``(barcode, product_name)`` rows to the Barcodes tab."""
        if not rows:
            return
        ws = self.get_worksheet(self.barcodes_tab_name)
        self._throttle_write()
        _with_retry(
            ws.append_rows,
            [[code, name] for code, name in rows],
            value_input_option="USER_ENTERED",
        )

    def get_max_sale_number(self, title: str) -> int:
        """Highest numeric sale number already in column A (0 if none)."""
        ws = self.get_worksheet(title)
        col = _with_retry(ws.col_values, 1)
        max_num = 0
        for cell in col[1:]:
            cell = (cell or "").strip()
            if cell.isdigit():
                max_num = max(max_num, int(cell))
        return max_num

    def append_sale(self, title: str, sale_number: int, product_name: str) -> None:
        """Write a single sale into row ``sale_number + 1`` (row 1 is header)."""
        self.append_sales_range(title, sale_number, [product_name])

    def append_sales_range(self, title: str, start_sale_number: int,
                           product_names: List[str]) -> None:
        """Write a contiguous run of sales in a single batched write call.

        ``start_sale_number`` is the sale number of the first product; rows are
        written contiguously starting at ``start_sale_number + 1`` (row 1 is the
        header). One API call covers the whole run regardless of length.
        """
        if not product_names:
            return
        ws = self.get_worksheet(title)
        first_row = start_sale_number + 1
        last_row = first_row + len(product_names) - 1
        values = [[start_sale_number + i, name]
                  for i, name in enumerate(product_names)]
        self._throttle_write()
        _with_retry(
            ws.update,
            range_name=f"A{first_row}:B{last_row}",
            values=values,
            value_input_option="USER_ENTERED",
        )