# PocketGuard — Student Expense Tracker (Python + Flet)

Offline-first student expense tracker and emergency fund manager built with Python, Flet (`flet`), SQLite (`sqlite3`), and `fpdf2`.

> **100% Offline & Private:** All student settings, expenses, and emergency fund records are stored locally on your device in an offline SQLite database (`pocketguard.db`) — no sign-up, cloud server, or internet connection required.

---

## Use on Android (No Coding Needed)

1. Open the **[Latest Release](https://github.com/deveshry03/student-expense-tracker-py/releases/latest)** (or tap the direct download link below) on your Android phone:
   - **Direct APK Download:** [`pocketguard-student.apk`](https://github.com/deveshry03/student-expense-tracker-py/releases/latest/download/pocketguard-student.apk)
   - *(Alternatively, signed-in GitHub users can download the `pocketguard-student-apk` artifact from the **[Actions](https://github.com/deveshry03/student-expense-tracker-py/actions)** tab.)*
2. Tap the downloaded `pocketguard-student.apk` file.
3. If Android asks to allow installing unknown apps, enable **Allow from this source** for your browser/Files app, then tap **Install**.
4. Launch **PocketGuard**, complete the quick 30-second setup, and start tracking offline.

---

## Run on Desktop (Windows, macOS, Linux)

Requires **Python 3.10+**.

```bash
git clone https://github.com/deveshry03/student-expense-tracker-py.git
cd student-expense-tracker-py
python -m venv .venv
```

**Windows (PowerShell):**
```powershell
.venv\Scripts\python.exe -m pip install flet fpdf2
.venv\Scripts\python.exe src/main.py
```

**macOS / Linux:**
```bash
source .venv/bin/activate
pip install flet fpdf2
python src/main.py
```

---

## Features

- **Dual Student Accounts**: Separates your **Expense Account** (Account 1) from your **Emergency Fund** (Account 2) with automatic monthly allowance splitting (fixed amount or percentage).
- **Offline SQLite Storage**: Persists settings, transactions, and credited allowance months locally in the app's data directory (`pocketguard.db`).
- **Smart Rolling Payday & Safe/Day Formula**:
  - Supports **Allowance Day (`1–31`)** with automatic clamping to the last day of shorter months.
  - **Date of Allowance Received** date picker (future dates blocked) computes your next payday 1 month ahead (clamping `29–31` on shorter months), falling back to Allowance Day if unset.
  - Shows `Safe/day = Expense Balance ÷ X days until [Next Payday Date]` with an overdue guardrail (`daysRemaining` clamped to `1` and an update banner on Home if payday has passed).
- **Core Screens**:
  - **Home Dashboard**: Dual-account cards, Safe/day indicator, monthly allowance banner, quick actions, spending breakdown, and recent activity.
  - **Expenses**: Search, category filter chips, and full **Add / Edit / Delete** support.
  - **Emergency Fund**: Goal progress bar, monthly streak counter, manual month credit, top-ups, and withdrawals.
  - **Settings**: **Dark / Light** app theme control, allowance rules, Date of Allowance Received picker, confirmation prompts before clearing data, and standalone **Export PDF Report**.
- **PDF Report Export (`fpdf2`)**: Saves a clean offline PDF report containing allowance details, date received, emergency fund progress bar, and an expense table with totals.

---

## Running Tests

```bash
# Windows
.venv\Scripts\python.exe -m pip install pytest
.venv\Scripts\python.exe -m pytest

# macOS / Linux
pip install pytest
pytest
```
