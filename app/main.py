from __future__ import annotations

import os
import queue
import threading
import traceback
import webbrowser
from datetime import datetime
from typing import List, Optional

import customtkinter as ctk

from . import barcodes, config
from .google_sheets import SheetClient, SheetsError
from .scanner import WebcamScanner, normalize_code
from .session import ScanSession

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")

ACCENT = "#2563eb"
ACCENT_HOVER = "#1d4ed8"
SUCCESS = "#16a34a"
WARN = "#ea580c"
ERROR = "#dc2626"
MUTED = ("gray45", "gray60")
CARD = ("gray94", "gray17")
CARD_INNER = ("white", "gray21")
SURFACE = ("gray90", "gray13")
CORNER = 14


class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.title("TikTok Barcodes")
        self.geometry("1040x740")
        self.minsize(940, 660)
        self.configure(fg_color=SURFACE)

        self._init_fonts()

        self.settings = config.load_settings()
        self.client: Optional[SheetClient] = None
        self.session: Optional[ScanSession] = None

        self.scanner = WebcamScanner()
        self.scan_queue: "queue.Queue[str]" = queue.Queue()
        self._scan_worker: Optional[threading.Thread] = None
        self._scan_worker_stop = threading.Event()
        self._preview_image = None
        self._camera_loop_running = False

        self.container = ctk.CTkFrame(self, fg_color="transparent")
        self.container.pack(fill="both", expand=True)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.show_setup_screen()

    def _init_fonts(self) -> None:
        self.font_brand = ctk.CTkFont(size=15, weight="bold")
        self.font_h1 = ctk.CTkFont(size=30, weight="bold")
        self.font_h2 = ctk.CTkFont(size=20, weight="bold")
        self.font_body = ctk.CTkFont(size=14)
        self.font_label = ctk.CTkFont(size=12, weight="bold")
        self.font_small = ctk.CTkFont(size=12)
        self.font_big = ctk.CTkFont(size=24, weight="bold")
        self.font_mono = ctk.CTkFont(family="Consolas", size=12)

    def _clear_container(self) -> None:
        for widget in self.container.winfo_children():
            widget.destroy()

    def _run_async(self, work, on_success, on_error=None) -> None:
        """Run ``work()`` off-thread, then dispatch the result on the UI thread."""
        def runner():
            try:
                result = work()
            except Exception as exc:
                err = exc
                self.after(0, lambda: (on_error or self._default_error)(err))
            else:
                self.after(0, lambda: on_success(result))

        threading.Thread(target=runner, daemon=True).start()

    def _default_error(self, exc: Exception) -> None:
        traceback.print_exc()
        self._show_message_dialog("Error", str(exc))

    def _primary_button(self, parent, text, command, **kw):
        kw.setdefault("height", 44)
        kw.setdefault("corner_radius", 10)
        kw.setdefault("font", self.font_body)
        return ctk.CTkButton(
            parent, text=text, command=command, fg_color=ACCENT,
            hover_color=ACCENT_HOVER, **kw)

    def _ghost_button(self, parent, text, command, **kw):
        kw.setdefault("height", 40)
        kw.setdefault("corner_radius", 10)
        kw.setdefault("font", self.font_body)
        return ctk.CTkButton(
            parent, text=text, command=command, fg_color="transparent",
            hover_color=CARD_INNER, border_width=1,
            border_color=("gray70", "gray40"),
            text_color=("gray20", "gray85"), **kw)

    def _show_message_dialog(self, title: str, message: str) -> None:
        dialog = ctk.CTkToplevel(self)
        dialog.title(title)
        dialog.geometry("460x240")
        dialog.configure(fg_color=SURFACE)
        dialog.transient(self)
        card = ctk.CTkFrame(dialog, corner_radius=CORNER, fg_color=CARD)
        card.pack(fill="both", expand=True, padx=16, pady=16)
        ctk.CTkLabel(card, text=title, font=self.font_h2).pack(
            pady=(18, 6), padx=20, anchor="w")
        box = ctk.CTkTextbox(card, wrap="word", fg_color=CARD_INNER,
                             corner_radius=10, font=self.font_small)
        box.pack(fill="both", expand=True, padx=18, pady=8)
        box.insert("1.0", message)
        box.configure(state="disabled")
        self._primary_button(card, "OK", dialog.destroy, width=120).pack(pady=(2, 16))
        dialog.after(60, dialog.lift)

    def show_setup_screen(self) -> None:
        self._clear_container()

        card = ctk.CTkFrame(self.container, corner_radius=18, fg_color=CARD,
                            width=560)
        card.place(relx=0.5, rely=0.5, anchor="center")
        pad = 38

        ctk.CTkLabel(card, text="TikTok Barcodes", font=self.font_h1).pack(
            padx=pad, pady=(36, 2))
        ctk.CTkLabel(card, text="Connect to your monthly Google Sheet to begin.",
                     font=self.font_body, text_color=MUTED).pack(padx=pad, pady=(0, 26))

        ctk.CTkLabel(card, text="SPREADSHEET URL", font=self.font_label,
                     text_color=MUTED).pack(anchor="w", padx=pad, pady=(0, 4))
        self.url_entry = ctk.CTkEntry(
            card, placeholder_text="https://docs.google.com/spreadsheets/d/...",
            height=44, corner_radius=10, font=self.font_body)
        self.url_entry.pack(fill="x", padx=pad)
        self.url_entry.insert(0, self.settings.get("spreadsheet_url", ""))

        opts = ctk.CTkFrame(card, fg_color="transparent")
        opts.pack(fill="x", padx=pad, pady=(18, 6))
        opts.grid_columnconfigure(0, weight=3)
        opts.grid_columnconfigure(1, weight=1)

        left = ctk.CTkFrame(opts, fg_color="transparent")
        left.grid(row=0, column=0, sticky="ew", padx=(0, 12))
        ctk.CTkLabel(left, text="BARCODES TAB", font=self.font_label,
                     text_color=MUTED).pack(anchor="w", pady=(0, 4))
        self.tab_entry = ctk.CTkEntry(left, height=40, corner_radius=10,
                                      font=self.font_body)
        self.tab_entry.pack(fill="x")
        self.tab_entry.insert(0, self.settings.get("barcodes_tab_name", "Barcodes"))

        right = ctk.CTkFrame(opts, fg_color="transparent")
        right.grid(row=0, column=1, sticky="ew")
        ctk.CTkLabel(right, text="MAX / SHEET", font=self.font_label,
                     text_color=MUTED).pack(anchor="w", pady=(0, 4))
        self.max_entry = ctk.CTkEntry(right, height=40, corner_radius=10,
                                      font=self.font_body)
        self.max_entry.pack(fill="x")
        self.max_entry.insert(0, str(self.settings.get("max_per_sheet", 300)))

        self.connect_btn = self._primary_button(card, "Connect", self._on_connect)
        self.connect_btn.pack(fill="x", padx=pad, pady=(22, 6))

        self.setup_status = ctk.CTkLabel(card, text="", font=self.font_small,
                                         text_color=MUTED, wraplength=480)
        self.setup_status.pack(padx=pad, pady=(2, 0))

        if not os.path.exists(config.CREDENTIALS_PATH):
            chip = ctk.CTkFrame(card, corner_radius=10, fg_color=("#fff4e6", "#3a2a14"))
            chip.pack(fill="x", padx=pad, pady=(14, 0))
            ctk.CTkLabel(
                chip, text="credentials.json not found - set up a Google OAuth "
                           "client first (see README).",
                font=self.font_small, text_color=WARN, wraplength=460).pack(
                padx=12, pady=10)

        ctk.CTkLabel(card, text="", height=8).pack()

    def _on_connect(self) -> None:
        url = self.url_entry.get().strip()
        tab = self.tab_entry.get().strip() or "Barcodes"
        try:
            max_per = int(self.max_entry.get().strip() or "300")
        except ValueError:
            self.setup_status.configure(text="Max per sheet must be a number.",
                                        text_color=ERROR)
            return
        if not url:
            self.setup_status.configure(text="Please paste your spreadsheet URL.",
                                        text_color=ERROR)
            return

        self.settings["spreadsheet_url"] = url
        self.settings["barcodes_tab_name"] = tab
        self.settings["max_per_sheet"] = max_per
        config.save_settings(self.settings)

        self.connect_btn.configure(state="disabled", text="Connecting...")
        self.setup_status.configure(
            text="Signing in to Google (a browser window may open)...",
            text_color=MUTED)

        def work():
            return SheetClient(url, barcodes_tab=tab, max_per_sheet=max_per)

        self._run_async(work, self._on_connected, self._on_connect_error)

    def _on_connect_error(self, exc: Exception) -> None:
        self.connect_btn.configure(state="normal", text="Connect")
        msg = str(exc) if isinstance(exc, SheetsError) else f"{exc}"
        self.setup_status.configure(text=msg, text_color=ERROR)
        traceback.print_exc()

    def _on_connected(self, client: SheetClient) -> None:
        self.client = client
        self.show_pick_sheet_screen()

    def show_pick_sheet_screen(self) -> None:
        self._clear_container()
        assert self.client is not None

        card = ctk.CTkFrame(self.container, corner_radius=18, fg_color=CARD,
                            width=520)
        card.place(relx=0.5, rely=0.5, anchor="center")
        pad = 38

        ctk.CTkLabel(card, text="Choose the starting sheet",
                     font=self.font_h2).pack(padx=pad, pady=(34, 4))
        ctk.CTkLabel(
            card, text="Scanning begins here and rolls to the next tab when full.",
            font=self.font_small, text_color=MUTED, wraplength=420).pack(
            padx=pad, pady=(0, 22))

        titles = self.client.list_day_sheet_titles()
        if not titles:
            ctk.CTkLabel(card, text="No day sheets were found in this spreadsheet.",
                         text_color=ERROR, font=self.font_body).pack(padx=pad, pady=16)
            self._ghost_button(card, "Back", self.show_setup_screen).pack(
                padx=pad, pady=(0, 30))
            return

        last = self.settings.get("last_starting_sheet", "")
        default = last if last in titles else titles[0]
        self.sheet_var = ctk.StringVar(value=default)
        ctk.CTkOptionMenu(
            card, values=titles, variable=self.sheet_var, height=44,
            corner_radius=10, font=self.font_body, fg_color=CARD_INNER,
            button_color=ACCENT, button_hover_color=ACCENT_HOVER,
            text_color=("gray20", "gray90")).pack(fill="x", padx=pad)

        self._primary_button(card, "Start scanning", self._on_pick_sheet).pack(
            fill="x", padx=pad, pady=(20, 8))
        self._ghost_button(card, "Back", self.show_setup_screen).pack(
            padx=pad, pady=(0, 28))

    def _on_pick_sheet(self) -> None:
        starting = self.sheet_var.get()
        self.settings["last_starting_sheet"] = starting
        config.save_settings(self.settings)

        def work():
            return ScanSession(self.client, starting)

        self._run_async(work, self._on_session_ready)

    def _on_session_ready(self, session: ScanSession) -> None:
        self.session = session
        self._start_scan_worker()
        self.show_main_screen()

    def show_main_screen(self) -> None:
        self._clear_container()
        assert self.session is not None

        root = ctk.CTkFrame(self.container, fg_color="transparent")
        root.pack(fill="both", expand=True, padx=24, pady=20)

        self._build_header(root)

        body = ctk.CTkFrame(root, fg_color="transparent")
        body.pack(fill="both", expand=True, pady=(16, 0))
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2, minsize=300)
        body.grid_rowconfigure(0, weight=1)

        self.tabs = ctk.CTkTabview(
            body, corner_radius=CORNER, fg_color=CARD,
            segmented_button_selected_color=ACCENT,
            segmented_button_selected_hover_color=ACCENT_HOVER)
        self.tabs.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        self.tabs.add("Scan")
        self.tabs.add("Generate")
        self._build_scan_tab(self.tabs.tab("Scan"))
        self._build_generate_tab(self.tabs.tab("Generate"))

        self._build_log_sidebar(body)
        self.log("Ready. Start scanning on the Scan tab.")

    def _build_header(self, parent) -> None:
        header = ctk.CTkFrame(parent, corner_radius=CORNER, fg_color=CARD)
        header.pack(fill="x")
        header.grid_columnconfigure(0, weight=0)
        header.grid_columnconfigure(1, weight=1)
        header.grid_columnconfigure(2, weight=0)

        badge = ctk.CTkFrame(header, corner_radius=10, fg_color=ACCENT, width=44,
                             height=44)
        badge.grid(row=0, column=0, rowspan=2, padx=(18, 14), pady=18)
        badge.grid_propagate(False)
        ctk.CTkLabel(badge, text="||||", font=ctk.CTkFont(size=18, weight="bold"),
                     text_color="white").place(relx=0.5, rely=0.5, anchor="center")

        info = ctk.CTkFrame(header, fg_color="transparent")
        info.grid(row=0, column=1, sticky="ew", pady=(16, 0))
        ctk.CTkLabel(info, text="ACTIVE SHEET", font=self.font_label,
                     text_color=MUTED).pack(anchor="w")
        self.sheet_name_label = ctk.CTkLabel(info, text="", font=self.font_h2)
        self.sheet_name_label.pack(anchor="w")

        prog = ctk.CTkFrame(header, fg_color="transparent")
        prog.grid(row=1, column=1, sticky="ew", pady=(2, 16), padx=(0, 10))
        self.progress = ctk.CTkProgressBar(prog, height=8, corner_radius=6,
                                           progress_color=ACCENT)
        self.progress.pack(fill="x", side="left", expand=True, pady=(6, 0))
        self.sheet_count_label = ctk.CTkLabel(prog, text="", font=self.font_small,
                                              text_color=MUTED)
        self.sheet_count_label.pack(side="left", padx=(12, 0))

        self._ghost_button(header, "Change sheet", self.show_pick_sheet_screen,
                           width=130).grid(row=0, column=2, rowspan=2,
                                           padx=(10, 18))
        self._refresh_sheet_label()

    def _refresh_sheet_label(self) -> None:
        s = self.session
        self.sheet_name_label.configure(text=s.current_sheet)
        self.sheet_count_label.configure(
            text=f"{s.current_sale} / {s.max_per_sheet}")
        frac = 0.0 if s.max_per_sheet <= 0 else min(1.0, s.current_sale / s.max_per_sheet)
        self.progress.set(frac)

    def _build_log_sidebar(self, parent) -> None:
        side = ctk.CTkFrame(parent, corner_radius=CORNER, fg_color=CARD)
        side.grid(row=0, column=1, sticky="nsew")
        side.grid_rowconfigure(1, weight=1)
        side.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(side, text="Activity", font=self.font_h2).grid(
            row=0, column=0, sticky="w", padx=20, pady=(18, 8))
        self.log_box = ctk.CTkTextbox(side, wrap="word", fg_color=CARD_INNER,
                                      corner_radius=10, font=self.font_mono)
        self.log_box.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))
        self.log_box.configure(state="disabled")

    def log(self, text: str) -> None:
        box = getattr(self, "log_box", None)
        if box is None:
            return
        try:
            if not box.winfo_exists():
                return
            box.configure(state="normal")
            box.insert("end", f"{datetime.now().strftime('%H:%M:%S')}  {text}\n")
            box.see("end")
            box.configure(state="disabled")
        except Exception:
            pass

    def _build_scan_tab(self, parent) -> None:
        parent.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            parent, text="Scan with a USB scanner (type + Enter) or test with the webcam.",
            font=self.font_small, text_color=MUTED).grid(
            row=0, column=0, sticky="w", padx=4, pady=(8, 12))

        entry_row = ctk.CTkFrame(parent, fg_color="transparent")
        entry_row.grid(row=1, column=0, sticky="ew", padx=4)
        entry_row.grid_columnconfigure(0, weight=1)
        self.scan_entry = ctk.CTkEntry(
            entry_row, placeholder_text="Scan or type a barcode, then press Enter",
            font=ctk.CTkFont(size=16), height=48, corner_radius=10)
        self.scan_entry.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.scan_entry.bind("<Return>", self._on_manual_scan)
        self._primary_button(entry_row, "Submit", self._on_manual_scan,
                             width=110, height=48).grid(row=0, column=1)
        self.scan_entry.focus_set()

        last_card = ctk.CTkFrame(parent, corner_radius=CORNER, fg_color=CARD_INNER)
        last_card.grid(row=2, column=0, sticky="ew", padx=4, pady=14)
        ctk.CTkLabel(last_card, text="LAST SCAN", font=self.font_label,
                     text_color=MUTED).pack(anchor="w", padx=18, pady=(14, 0))
        self.last_scan_label = ctk.CTkLabel(
            last_card, text="Waiting for first scan...", font=self.font_big,
            text_color=MUTED, anchor="w", justify="left", wraplength=460)
        self.last_scan_label.pack(anchor="w", fill="x", padx=18, pady=(2, 16))

        cam_head = ctk.CTkFrame(parent, fg_color="transparent")
        cam_head.grid(row=3, column=0, sticky="ew", padx=4, pady=(2, 6))
        self.cam_btn = ctk.CTkButton(
            cam_head, text="Start Camera", command=self._toggle_camera,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, corner_radius=10, height=38,
            width=150, font=self.font_body)
        self.cam_btn.pack(side="left")
        self.cam_status = ctk.CTkLabel(cam_head, text="Camera off",
                                       font=self.font_small, text_color=MUTED)
        self.cam_status.pack(side="left", padx=14)
        if not WebcamScanner.is_available():
            self.cam_btn.configure(state="disabled")
            self.cam_status.configure(
                text="Webcam unavailable (install opencv-python + pyzbar).")

        preview_frame = ctk.CTkFrame(parent, corner_radius=CORNER,
                                     fg_color=("gray85", "gray10"), height=260)
        preview_frame.grid(row=4, column=0, sticky="nsew", padx=4, pady=(4, 6))
        preview_frame.grid_propagate(False)
        parent.grid_rowconfigure(4, weight=1)
        self.preview_label = ctk.CTkLabel(
            preview_frame, text="Camera preview appears here",
            font=self.font_small, text_color=MUTED)
        self.preview_label.place(relx=0.5, rely=0.5, anchor="center")

    def _on_manual_scan(self, _event=None) -> None:
        code = normalize_code(self.scan_entry.get())
        self.scan_entry.delete(0, "end")
        if code:
            self.scan_queue.put(code)

    def _toggle_camera(self) -> None:
        if self.scanner.is_running():
            self.scanner.stop()
            self.cam_btn.configure(text="Start Camera", fg_color=ACCENT,
                                   hover_color=ACCENT_HOVER)
            self.cam_status.configure(text="Camera off", text_color=MUTED)
            self.preview_label.configure(image=None, text="Camera preview appears here")
            self._preview_image = None
            return
        try:
            self.scanner.start()
        except RuntimeError as exc:
            self.cam_status.configure(text=str(exc), text_color=ERROR)
            return
        self.cam_btn.configure(text="Stop Camera", fg_color=ERROR,
                               hover_color="#b91c1c")
        self.cam_status.configure(text="Scanning from webcam...", text_color=SUCCESS)
        self.preview_label.configure(text="")
        if not self._camera_loop_running:
            self._camera_loop_running = True
            self._camera_loop()

    def _camera_loop(self) -> None:
        if not self.scanner.is_running():
            self._camera_loop_running = False
            if self.scanner.error:
                self.cam_status.configure(text=self.scanner.error, text_color=ERROR)
                self.cam_btn.configure(text="Start Camera", fg_color=ACCENT,
                                       hover_color=ACCENT_HOVER)
            return

        frame = self.scanner.get_frame()
        if frame is not None:
            disp = frame.copy()
            disp.thumbnail((460, 300))
            self._preview_image = ctk.CTkImage(light_image=disp, size=disp.size)
            self.preview_label.configure(image=self._preview_image, text="")

        code = self.scanner.poll_code()
        if code:
            self.scan_queue.put(code)

        self.after(33, self._camera_loop)

    def _start_scan_worker(self) -> None:
        self._scan_worker_stop.clear()
        self._scan_worker = threading.Thread(target=self._scan_worker_run, daemon=True)
        self._scan_worker.start()

    def _scan_worker_run(self) -> None:
        while not self._scan_worker_stop.is_set():
            try:
                first = self.scan_queue.get(timeout=0.2)
            except queue.Empty:
                continue

            batch = [first]
            while len(batch) < 200:
                try:
                    batch.append(self.scan_queue.get_nowait())
                except queue.Empty:
                    break

            try:
                results = self.session.process_codes(batch)
            except Exception as exc:
                self.after(0, lambda e=exc: self.log(f"ERROR writing scan: {e}"))
                continue
            for result in results:
                self.after(0, lambda r=result: self._show_scan_result(r))

    def _show_scan_result(self, result) -> None:
        try:
            if not self.last_scan_label.winfo_exists():
                self.log(result.message)
                return
        except Exception:
            return

        if result.status == "ok":
            text = f"#{result.sale_number}   {result.product}"
            self.last_scan_label.configure(text=text, text_color=SUCCESS)
            tag = "OK  "
            if result.rolled_over:
                self.log(f"-> rolled over to {result.sheet}")
            self.log(f"{tag}[{result.sheet}] {result.message}")
            self._refresh_sheet_label()
        elif result.status == "unknown":
            self.last_scan_label.configure(text=f"Unknown code: {result.code}",
                                           text_color=WARN)
            self.log(f"SKIP {result.message}")
        else:
            self.last_scan_label.configure(text="Sheet full", text_color=ERROR)
            self.log(f"FULL {result.message}")
            self._show_message_dialog("Sheet full", result.message)

    def _build_generate_tab(self, parent) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            parent, text="Enter one product name per line, then generate barcodes.",
            font=self.font_small, text_color=MUTED).grid(
            row=0, column=0, sticky="w", padx=4, pady=(8, 10))

        self.products_box = ctk.CTkTextbox(
            parent, wrap="word", fg_color=CARD_INNER, corner_radius=10,
            font=self.font_body)
        self.products_box.grid(row=1, column=0, sticky="nsew", padx=4)

        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.grid(row=2, column=0, sticky="ew", padx=4, pady=14)
        ctk.CTkLabel(row, text="Barcode length", font=self.font_small).pack(side="left")
        self.len_entry = ctk.CTkEntry(row, width=70, height=40, corner_radius=10)
        self.len_entry.pack(side="left", padx=(8, 20))
        self.len_entry.insert(0, str(self.settings.get("barcode_length", 12)))

        self.generate_btn = self._primary_button(
            row, "Generate barcodes", self._on_generate, width=180)
        self.generate_btn.pack(side="left")
        self._ghost_button(row, "Open output folder", self._open_output_folder,
                           width=160).pack(side="left", padx=10)

        self.gen_status = ctk.CTkLabel(parent, text="", font=self.font_small,
                                       text_color=MUTED, wraplength=560,
                                       anchor="w", justify="left")
        self.gen_status.grid(row=3, column=0, sticky="ew", padx=4, pady=(0, 8))

    def _on_generate(self) -> None:
        raw = self.products_box.get("1.0", "end")
        products: List[str] = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if not products:
            self.gen_status.configure(text="Enter at least one product name.",
                                      text_color=ERROR)
            return
        try:
            length = int(self.len_entry.get().strip() or "12")
        except ValueError:
            self.gen_status.configure(text="Barcode length must be a number.",
                                      text_color=ERROR)
            return

        self.settings["barcode_length"] = length
        config.save_settings(self.settings)

        self.generate_btn.configure(state="disabled", text="Generating...")
        self.gen_status.configure(text="Generating and writing to the Barcodes tab...",
                                  text_color=MUTED)

        def work():
            return barcodes.generate_for_products(products, self.client, length=length)

        self._run_async(work, self._on_generated, self._on_generate_error)

    def _on_generated(self, summary: dict) -> None:
        self.generate_btn.configure(state="normal", text="Generate barcodes")
        count = len(summary["codes"])
        self.gen_status.configure(
            text=f"Created {count} barcodes. PDF saved to {summary['pdf_path']}",
            text_color=SUCCESS)
        self.log(f"Generated {count} barcodes -> {summary['pdf_path']}")
        if self.session is not None:
            self.session.refresh_barcode_map()
        self.products_box.delete("1.0", "end")

    def _on_generate_error(self, exc: Exception) -> None:
        self.generate_btn.configure(state="normal", text="Generate barcodes")
        self.gen_status.configure(text=str(exc), text_color=ERROR)
        traceback.print_exc()

    def _open_output_folder(self) -> None:
        path = config.ensure_output_dir()
        try:
            os.startfile(path)
        except AttributeError:
            webbrowser.open(f"file://{path}")

    def _on_close(self) -> None:
        self._scan_worker_stop.set()
        try:
            self.scanner.stop()
        except Exception:
            pass
        self.destroy()


def main() -> None:
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()