from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fpdf import FPDF
from fpdf.fonts import FontFace

from ledger import (
    TrackerState,
    compute_allowance_split,
    format_date_iso,
    format_display_date,
    format_money,
    get_account_balance,
    get_emergency_streak_months,
    get_payday_cycle_info,
    get_safe_daily_spend,
)

FONT_FAMILY = "PocketDejaVu"


def _find_font_pair() -> tuple[Path, Path] | None:
    """Locate bundled Unicode TTF fonts (supporting ₹ U+20B9) with system fallback."""
    assets_fonts = Path(__file__).resolve().parent / "assets" / "fonts"
    regular = assets_fonts / "DejaVuSans.ttf"
    bold = assets_fonts / "DejaVuSans-Bold.ttf"
    if regular.exists() and bold.exists():
        return regular, bold

    win_reg = Path("C:/Windows/Fonts/segoeui.ttf")
    win_bold = Path("C:/Windows/Fonts/segoeuib.ttf")
    if win_reg.exists() and win_bold.exists():
        return win_reg, win_bold

    return None


def _safe_text(text: str, unicode_ready: bool) -> str:
    if unicode_ready:
        return text
    return text.replace("₹", "Rs.").encode("latin-1", "replace").decode("latin-1")


class _ReportPDF(FPDF):
    def __init__(self, font_name: str, unicode_ready: bool) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self._font_name = font_name
        self._unicode_ready = unicode_ready
        self.set_auto_page_break(auto=True, margin=16)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(self._font_name, "", 8)
        self.set_text_color(120, 130, 145)
        self.cell(
            0,
            6,
            _safe_text(
                f"PocketGuard Offline Student Tracker  •  Page {self.page_no()}",
                self._unicode_ready,
            ),
            align="C",
        )


def build_pdf_report_bytes(state: TrackerState, generated_at: datetime | None = None) -> bytes:
    """Render a clean PDF summary of allowance rules, emergency fund progress, and expenses."""
    now = generated_at or datetime.now()
    settings = state.settings
    symbol = settings.currency_symbol
    split = compute_allowance_split(settings)
    expense_balance = get_account_balance(state.transactions, "expense")
    emergency_balance = get_account_balance(state.transactions, "emergency")
    cycle = get_payday_cycle_info(
        settings.allowance_day,
        settings.last_allowance_received_date,
        now.date(),
    )
    days_until_next = cycle.days_remaining
    next_allowance_dt = cycle.next_payday
    safe_daily = get_safe_daily_spend(
        expense_balance,
        now.date(),
        allowance_day=settings.allowance_day,
        last_allowance_received_date=settings.last_allowance_received_date,
    )
    streak = get_emergency_streak_months(state.transactions)
    goal = max(0.0, float(settings.emergency_goal))
    progress_pct = min(100, round((emergency_balance / goal) * 100)) if goal > 0 else 0

    font_pair = _find_font_pair()
    if font_pair is not None:
        font_name = FONT_FAMILY
        unicode_ready = True
    else:
        font_name = "Helvetica"
        unicode_ready = False

    pdf = _ReportPDF(font_name=font_name, unicode_ready=unicode_ready)
    if font_pair is not None:
        pdf.add_font(font_name, "", str(font_pair[0]))
        pdf.add_font(font_name, "B", str(font_pair[1]))

    def t(value: str) -> str:
        return _safe_text(value, unicode_ready)

    pdf.add_page()

    # Header banner
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(10, 10, 190, 28, style="F")
    pdf.set_xy(16, 14)
    pdf.set_text_color(56, 189, 248)
    pdf.set_font(font_name, "B", 16)
    pdf.cell(0, 8, t("PocketGuard — Student Expense Report"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(16)
    pdf.set_text_color(226, 232, 240)
    pdf.set_font(font_name, "", 10)
    pdf.cell(
        0,
        6,
        t(
            f"Student: {settings.student_name}   |   Currency: {settings.currency_code} ({symbol})   |   Generated: {now.strftime('%d %b %Y, %I:%M %p')}"
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(10)

    # Section 1: Allowance Details
    pdf.set_text_color(15, 23, 42)
    pdf.set_font(font_name, "B", 12)
    pdf.cell(0, 8, t("Allowance & Account Overview"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(203, 213, 225)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(3)

    day_note = (
        f"Day {settings.allowance_day} (last day in shorter months)"
        if settings.allowance_day > 28
        else f"Day {settings.allowance_day} of each month"
    )
    date_received = format_display_date(settings.last_allowance_received_date)

    allowance_rows = [
        ("Monthly Allowance", format_money(split.total_allowance, symbol)),
        ("Allowance Day", day_note),
        ("Date of Allowance Received", date_received),
        (
            "Monthly Split",
            f"Expense: {format_money(split.to_expense, symbol)}   |   Emergency: {format_money(split.to_emergency, symbol)}",
        ),
        ("Current Expense Balance", format_money(expense_balance, symbol)),
        (
            "Safe Daily Spend",
            f"{format_money(safe_daily, symbol)}/day (Balance ÷ {days_until_next} days until {format_display_date(format_date_iso(next_allowance_dt))})",
        ),
    ]

    pdf.set_font(font_name, "", 10)
    for idx, (label, val) in enumerate(allowance_rows):
        fill = idx % 2 == 0
        pdf.set_fill_color(248, 250, 252) if fill else pdf.set_fill_color(255, 255, 255)
        pdf.set_font(font_name, "B", 9.5)
        pdf.set_text_color(51, 65, 85)
        pdf.cell(68, 7.5, t(f"  {label}"), border=0, fill=fill)
        pdf.set_font(font_name, "", 9.5)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(122, 7.5, t(val), border=0, fill=fill, new_x="LMARGIN", new_y="NEXT")

    pdf.ln(6)

    # Section 2: Emergency Fund Progress
    pdf.set_text_color(15, 23, 42)
    pdf.set_font(font_name, "B", 12)
    pdf.cell(0, 8, t("Emergency Fund Progress"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(203, 213, 225)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(3)

    pdf.set_fill_color(236, 253, 245)
    pdf.set_draw_color(16, 185, 129)
    box_y = pdf.get_y()
    pdf.rect(10, box_y, 190, 24, style="DF")

    pdf.set_xy(14, box_y + 3)
    pdf.set_font(font_name, "B", 10)
    pdf.set_text_color(6, 95, 70)
    pdf.cell(
        95,
        6,
        t(f"Saved: {format_money(emergency_balance, symbol)} / Goal: {format_money(goal, symbol)}"),
    )
    pdf.set_font(font_name, "B", 10)
    pdf.cell(
        87,
        6,
        t(f"{progress_pct}% achieved   •   {streak} mo streak"),
        align="R",
        new_x="LMARGIN",
        new_y="NEXT",
    )

    # Visual progress bar
    bar_x, bar_y, bar_w, bar_h = 14, box_y + 13, 182, 5.5
    pdf.set_fill_color(209, 250, 229)
    pdf.rect(bar_x, bar_y, bar_w, bar_h, style="F")
    if progress_pct > 0:
        pdf.set_fill_color(16, 185, 129)
        pdf.rect(bar_x, bar_y, bar_w * (progress_pct / 100.0), bar_h, style="F")

    pdf.set_y(box_y + 30)

    # Section 3: Expense Table
    pdf.set_text_color(15, 23, 42)
    pdf.set_font(font_name, "B", 12)
    expenses = [
        tx
        for tx in state.transactions
        if tx.account == "expense" and tx.kind == "expense" and tx.direction == "debit"
    ]
    pdf.cell(0, 8, t(f"Expense Ledger ({len(expenses)} entries)"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(203, 213, 225)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(3)

    if not expenses:
        pdf.set_font(font_name, "", 10)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(0, 8, t("No expense transactions recorded yet."), new_x="LMARGIN", new_y="NEXT")
    else:
        total_expenses = sum(tx.amount for tx in expenses)
        pdf.set_font(font_name, "", 9)
        pdf.set_text_color(15, 23, 42)

        headings_style = FontFace(
            emphasis="BOLD",
            color=(255, 255, 255),
            fill_color=(15, 23, 42),
            size_pt=9.5,
        )
        total_style = FontFace(
            emphasis="BOLD",
            color=(15, 23, 42),
            fill_color=(224, 242, 254),
            size_pt=9.5,
        )

        with pdf.table(
            col_widths=(28, 42, 86, 34),
            text_align=("LEFT", "LEFT", "LEFT", "RIGHT"),
            headings_style=headings_style,
            borders_layout="HORIZONTAL_LINES",
            line_height=6.5,
            padding=2,
        ) as table:
            header = table.row()
            for col_name in ("Date", "Category", "Note", "Amount"):
                header.cell(t(col_name))

            for idx, tx in enumerate(expenses):
                row_style = (
                    FontFace(fill_color=(248, 250, 252))
                    if idx % 2 == 1
                    else FontFace(fill_color=(255, 255, 255))
                )
                row = table.row(style=row_style)
                row.cell(t(tx.date))
                row.cell(t(tx.category))
                row.cell(t(tx.note))
                row.cell(t(format_money(tx.amount, symbol)))

            footer = table.row(style=total_style)
            footer.cell(t("TOTAL"))
            footer.cell("")
            footer.cell(t(f"{len(expenses)} expense(s)"))
            footer.cell(t(format_money(total_expenses, symbol)))

    return bytes(pdf.output())
