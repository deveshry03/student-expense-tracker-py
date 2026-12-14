# PocketGuard — Student Expense Tracker (Python + Flet)

Offline-first student expense tracker and emergency fund manager built with Python, Flet, SQLite (`sqlite3`), and `fpdf2`.

## Features

- **Offline SQLite Storage**: Stores settings, dual-account ledger transactions, and credited allowance cycles locally in the app's data directory (`pocketguard.db`).
- **Student & Allowance Rules**: Configure student name, currency (`₹` default), monthly allowance, Allowance Day (`1–31` with automatic fallback to the last day of shorter months), Date of Allowance Received date picker, and Emergency Fund goal.
- **Core Screens**:
  - **Home Dashboard**: Dual-account balances, safe daily spend, monthly allowance split banner, quick actions, category spending snapshot, and recent activity.
  - **Expenses**: Search, category filters, and full Add / Edit / Delete support.
  - **Emergency Fund**: Goal progress tracker, monthly auto-save rules, manual month crediting, top-ups, and withdrawals.
  - **Settings**: Clean allowance rule editor, Date of Allowance Received picker, and standalone **Export PDF Report** button.
- **PDF Export**: Generates an offline PDF report with allowance details, date received, emergency fund progress, and expense table via `fpdf2`.
- **Android APK Build**: Configured with `pyproject.toml` and `.github/workflows/build-apk.yml` for `flet build apk`.

## Local Development

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install flet fpdf2 pytest
.venv\Scripts\python.exe src/main.py
```

Run tests:

```bash
.venv\Scripts\python.exe -m pytest
```

## Download APK on Android

Once pushed to GitHub (`main` branch), the **Build Android APK** workflow automatically builds `pocketguard-student.apk` and publishes it:

- **Direct Android download (GitHub Releases)**: `https://github.com/<your-username>/<your-repo>/releases/latest/download/pocketguard-student.apk`
- **Workflow Artifacts**: Open the repository **Actions** tab → **Build Android APK** → download `pocketguard-student-apk`.

