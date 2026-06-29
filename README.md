# TikTok Barcodes App

A Windows desktop app for TikTok auction items that:

1. **Generates** random numeric barcodes for a list of products, writes each
   `BARCODE` + `PRODUCT NAME` into your Google Sheet's `Barcodes` tab, and
   produces printable barcode labels (PNG + a combined PDF).
2. **Scans** barcodes (USB scanner or webcam), looks up the matching
   product, and appends an incrementing **Sale Number** + **Product Name** onto
   the current day sheet. When a sheet reaches its limit (300 sales by default)
   it automatically rolls over to the next tab.

---

## 1. Requirements

- Windows 10/11
- Python 3.9+ (tested on 3.9)
- A Google account with access to your monthly spreadsheet

Install the Python dependencies:

```powershell
pip install -r requirements.txt
```

> **Note (pyzbar):** On Windows `pyzbar` ships the ZBar DLLs it needs. If you
> ever see a `Unable to find zbar shared library` error, install the
> [Visual C++ Redistributable for Visual Studio 2013](https://www.microsoft.com/en-us/download/details.aspx?id=40784).

---

## 2. Google OAuth setup (one time)

The app signs in with your Google account the first time you run it. To allow
that, create an OAuth client:

1. Go to the [Google Cloud Console](https://console.cloud.google.com/).
2. Create (or pick) a project.
3. **APIs & Services -> Library** -> enable both:
   - **Google Sheets API**
   - **Google Drive API**
4. **APIs & Services -> OAuth consent screen** -> choose **External**, fill in
   the app name/email, and add your own Google account under **Test users**.
5. **APIs & Services -> Credentials -> Create Credentials -> OAuth client ID** ->
   Application type **Desktop app**.
6. Download the JSON and save it in this project folder as **`credentials.json`**.

On first run a browser window opens asking you to sign in and approve access.
A `token.json` file is then cached so you won't need to sign in again.

---

## 3. Prepare your spreadsheet

- Create one spreadsheet for the month.
- Add a tab named **`Barcodes`** with headers in row 1:
  `BARCODE` in `A1`, `PRODUCT NAME` in `B1`.
- Create your day sheets in left-to-right order, e.g.
  `MONDAY 29/06 PT1`, `MONDAY 29/06 PT2`, `TUESDAY 30/06 PT1`, ...
  Each day sheet should have headers in row 1:
  `Sale Number` in `A1`, `Product Name` in `B1`.

The app **navigates existing tabs** (it does not create them), so make sure all
the tabs you need for the month exist before scanning.

---

## 4. Run the app

```powershell
python -m app.main
```

On first launch (the connect screen):

1. Paste your **spreadsheet URL** (saved for next time).
2. Optionally adjust the **Barcodes tab** name (default `Barcodes`) and the
   **max sales per sheet** (default `300`).
3. Click **Connect** and sign in with Google (browser opens once).
4. Pick the **starting day sheet** from the dropdown.

### Generate barcodes

- Open the **Generate** tab.
- Enter one product name per line.
- Optionally set the **barcode length** (default 12 digits).
- Click **Generate barcodes** — the app creates a unique random numeric
  Code128 barcode for each product, appends `barcode + name` to the `Barcodes`
  tab, and writes label images + a `labels.pdf` into the `output/` folder for
  printing.

### Scan barcodes

- Open the **Scan** tab.
- **USB scanner:** keep the input box focused; scanning types the number and
  presses Enter automatically — each scan is logged to the day sheet.
- **Webcam (testing):** click **Start Camera** to decode codes from your
  computer's webcam.
- Each recognised scan appends the next sale number + product name to the
  current sheet. When the sheet hits its limit (300 by default) it advances to
  the next tab automatically.

---

## 5. Build a standalone .exe (optional)

To create a single Windows executable you can share (no Python needed on the
target machine):

```powershell
pip install pyinstaller
pyinstaller --noconfirm --clean TikTokBarcodes.spec
```

The build appears at `dist/TikTokBarcodes.exe`. To run it:

1. Put `dist/TikTokBarcodes.exe` in a folder of its own.
2. Place your **`credentials.json`** next to the `.exe`.
3. Double-click the `.exe`. It creates `settings.json`, `token.json`, and an
   `output/` folder in that same folder on first use.

---

## Files

| File | Purpose |
| --- | --- |
| `app/main.py` | GUI entry point |
| `app/google_sheets.py` | Google Sheets auth + read/write helpers |
| `app/barcodes.py` | Barcode generation + label rendering |
| `app/scanner.py` | Webcam + USB/manual scan input |
| `app/session.py` | Scan session: sale counter + sheet rollover |
| `app/config.py` | Local settings persistence |
| `run.py` | Entry script used to build the .exe |
| `TikTokBarcodes.spec` | PyInstaller build config |
| `settings.json` | Saved spreadsheet URL / preferences (auto-created) |
| `credentials.json` | Your Google OAuth client (you provide) |
| `token.json` | Cached sign-in (auto-created) |
| `output/` | Generated barcode labels |
