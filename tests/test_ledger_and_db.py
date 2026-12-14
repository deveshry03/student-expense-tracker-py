from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import sys

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from db import PocketGuardDB  # noqa: E402
from ledger import (  # noqa: E402
    StudentSettings,
    add_account_credit,
    add_expense_transaction,
    add_one_month_clamped,
    apply_auto_monthly_allowance,
    compute_allowance_split,
    create_initial_state,
    credit_monthly_allowance,
    delete_transaction,
    effective_allowance_day,
    format_money,
    get_account_balance,
    get_days_until_next_allowance,
    get_emergency_streak_months,
    get_monthly_expenses_total,
    get_next_allowance_date,
    get_payday_cycle_info,
    get_safe_daily_spend,
    transfer_between_accounts,
    update_transaction,
    withdraw_from_emergency,
)
from pdf_report import build_pdf_report_bytes  # noqa: E402


def test_allowance_split_fixed_and_percent() -> None:
    s_fixed = StudentSettings(
        monthly_allowance=10000, emergency_split_mode="fixed", emergency_split_value=2000
    )
    assert compute_allowance_split(s_fixed) == compute_allowance_split(s_fixed)
    sp = compute_allowance_split(s_fixed)
    assert (sp.total_allowance, sp.to_emergency, sp.to_expense) == (10000, 2000, 8000)

    s_pct = StudentSettings(
        monthly_allowance=10000, emergency_split_mode="percent", emergency_split_value=25
    )
    sp_pct = compute_allowance_split(s_pct)
    assert (sp_pct.total_allowance, sp_pct.to_emergency, sp_pct.to_expense) == (
        10000,
        2500,
        7500,
    )

    s_cap = StudentSettings(
        monthly_allowance=1500, emergency_split_mode="fixed", emergency_split_value=3000
    )
    sp_cap = compute_allowance_split(s_cap)
    assert (sp_cap.total_allowance, sp_cap.to_emergency, sp_cap.to_expense) == (
        1500,
        1500,
        0,
    )


def test_allowance_day_1_to_31_shorter_month_fallback() -> None:
    assert effective_allowance_day(2026, 1, 31) == 31
    assert effective_allowance_day(2026, 2, 31) == 28
    assert effective_allowance_day(2024, 2, 31) == 29  # leap year
    assert effective_allowance_day(2026, 4, 31) == 30
    assert effective_allowance_day(2026, 2, 29) == 28

    state = create_initial_state(date(2026, 2, 1))
    state.settings.onboarding_complete = True
    state.settings.allowance_day = 31
    state.settings.allowance_start_month = "2026-02"

    # Feb 27 < effective day 28 -> should not credit
    before, m_before, _ = apply_auto_monthly_allowance(state, date(2026, 2, 27))
    assert m_before is None
    assert get_account_balance(before.transactions, "expense") == 0

    # Feb 28 == effective day 28 -> credits and records received date
    on_end, m_end, _ = apply_auto_monthly_allowance(before, date(2026, 2, 28))
    assert m_end == "2026-02"
    assert on_end.settings.last_allowance_received_date == "2026-02-28"
    assert get_account_balance(on_end.transactions, "expense") == 8000
    assert get_account_balance(on_end.transactions, "emergency") == 2000


def test_credit_once_and_group_delete() -> None:
    state = create_initial_state(date(2026, 12, 1))
    state, credited, _ = credit_monthly_allowance(state, "2026-12", date(2026, 12, 1))
    assert credited is True
    assert get_emergency_streak_months(state.transactions) == 1

    # Duplicate month blocked
    state2, credited2, _ = credit_monthly_allowance(state, "2026-12", date(2026, 12, 5))
    assert credited2 is False
    assert len(state2.transactions) == 2

    # Deleting one entry removes paired group and unlocks month
    cleaned = delete_transaction(state2, state2.transactions[0].id)
    assert len(cleaned.transactions) == 0
    assert cleaned.credited_months == []


def test_expense_add_edit_delete_transfers_and_withdraw() -> None:
    state = create_initial_state(date(2026, 12, 1))
    state, _, _ = credit_monthly_allowance(state, "2026-12", date(2026, 12, 1))
    state = add_expense_transaction(
        state,
        amount=450,
        category="Food & Canteen",
        note="Lunch & coffee",
        tx_date="2026-12-02",
    )
    assert get_monthly_expenses_total(state.transactions, "2026-12") == 450
    assert get_account_balance(state.transactions, "expense") == 7550

    # Edit the expense
    exp_id = state.transactions[0].id
    state = update_transaction(
        state,
        exp_id,
        amount=600,
        category="Books & Study",
        note="Python textbook",
        tx_date="2026-12-03",
    )
    assert get_monthly_expenses_total(state.transactions, "2026-12") == 600
    assert get_account_balance(state.transactions, "expense") == 7400
    assert state.transactions[0].category == "Books & Study"

    # Extra income + transfer + withdraw
    state = add_account_credit(
        state,
        account="expense",
        amount=500,
        category="Extra Income",
        note="Tutoring",
        tx_date="2026-12-04",
    )
    state = transfer_between_accounts(
        state,
        from_account="expense",
        to_account="emergency",
        amount=500,
        note="Saved extra",
        tx_date="2026-12-05",
    )
    state = withdraw_from_emergency(
        state,
        amount=1000,
        reason="Clinic visit",
        tx_date="2026-12-06",
        move_to_expense_account=True,
    )
    assert get_account_balance(state.transactions, "emergency") == 1500
    assert get_account_balance(state.transactions, "expense") == 8400

    # Delete the edited expense
    state = delete_transaction(state, exp_id)
    assert get_monthly_expenses_total(state.transactions, "2026-12") == 0


def test_safe_daily_spend_and_money_formatting() -> None:
    # Allowance day 1: Dec 15 -> Jan 1 = 17 days
    assert get_next_allowance_date(1, date(2026, 12, 15)) == date(2027, 1, 1)
    assert get_days_until_next_allowance(1, date(2026, 12, 15)) == 17
    assert get_safe_daily_spend(3400, date(2026, 12, 15), allowance_day=1) == 200

    # Before allowance day 20: Dec 15 -> Dec 20 = 5 days
    assert get_next_allowance_date(20, date(2026, 12, 15)) == date(2026, 12, 20)
    assert get_days_until_next_allowance(20, date(2026, 12, 15)) == 5
    assert get_safe_daily_spend(1000, date(2026, 12, 15), allowance_day=20) == 200

    # On allowance day 5: Dec 5 -> Jan 5 = 31 days
    assert get_next_allowance_date(5, date(2026, 12, 5)) == date(2027, 1, 5)
    assert get_days_until_next_allowance(5, date(2026, 12, 5)) == 31

    # Shorter month fallback: allowance day 31 in Feb 2026
    assert get_next_allowance_date(31, date(2026, 2, 10)) == date(2026, 2, 28)
    assert get_days_until_next_allowance(31, date(2026, 2, 10)) == 18
    assert get_next_allowance_date(31, date(2026, 2, 28)) == date(2026, 3, 31)
    assert get_days_until_next_allowance(31, date(2026, 2, 28)) == 31

    assert get_safe_daily_spend(-100, date(2026, 12, 15), allowance_day=1) == 0
    assert format_money(125000, "₹") == "₹1,25,000"
    assert format_money(-450.5, "₹") == "-₹450.50"


def test_rolling_payday_cycle_and_overdue_guardrail() -> None:
    # 1 month after received date with clamping for 29/30/31
    assert add_one_month_clamped(date(2026, 1, 31)) == date(2026, 2, 28)
    assert add_one_month_clamped(date(2024, 1, 31)) == date(2024, 2, 29)
    assert add_one_month_clamped(date(2026, 3, 31)) == date(2026, 4, 30)
    assert add_one_month_clamped(date(2026, 12, 10)) == date(2027, 1, 10)

    # Normal cycle based on Date of Allowance Received
    cycle = get_payday_cycle_info(
        allowance_day=1,
        last_allowance_received_date="2026-12-10",
        today=date(2026, 12, 15),
    )
    assert cycle.used_received_date is True
    assert cycle.next_payday == date(2027, 1, 10)
    assert cycle.days_remaining == 26
    assert cycle.is_overdue is False
    assert (
        get_safe_daily_spend(
            2600,
            today=date(2026, 12, 15),
            allowance_day=1,
            last_allowance_received_date="2026-12-10",
        )
        == 100
    )

    # Overdue guardrail: today past next_payday -> days_remaining clamped to 1
    overdue_past = get_payday_cycle_info(
        allowance_day=1,
        last_allowance_received_date="2026-11-10",
        today=date(2026, 12, 15),
    )
    assert overdue_past.next_payday == date(2026, 12, 10)
    assert overdue_past.raw_days_remaining == -5
    assert overdue_past.days_remaining == 1
    assert overdue_past.is_overdue is True
    assert (
        get_safe_daily_spend(
            1200,
            today=date(2026, 12, 15),
            allowance_day=1,
            last_allowance_received_date="2026-11-10",
        )
        == 1200
    )

    # Overdue guardrail: today == next_payday (raw_days == 0) -> clamped to 1
    overdue_exact = get_payday_cycle_info(
        allowance_day=1,
        last_allowance_received_date="2026-11-15",
        today=date(2026, 12, 15),
    )
    assert overdue_exact.raw_days_remaining == 0
    assert overdue_exact.days_remaining == 1
    assert overdue_exact.is_overdue is True

    # Empty received date falls back to Allowance Day (1-31)
    fallback = get_payday_cycle_info(
        allowance_day=20,
        last_allowance_received_date="",
        today=date(2026, 12, 15),
    )
    assert fallback.used_received_date is False
    assert fallback.next_payday == date(2026, 12, 20)
    assert fallback.days_remaining == 5
    assert fallback.is_overdue is False


def test_sqlite_persistence_roundtrip(tmp_path: Path) -> None:
    db_file = tmp_path / "pocketguard.db"
    db = PocketGuardDB(db_file)

    state = create_initial_state(date(2026, 12, 1))
    state.settings.student_name = "Aarav"
    state.settings.allowance_day = 31
    state.settings.onboarding_complete = True
    state.settings.theme_mode = "light"
    state, _, _ = credit_monthly_allowance(state, "2026-12", date(2026, 12, 15))
    state = add_expense_transaction(
        state,
        amount=320,
        category="Food & Canteen",
        note="Mess snacks",
        tx_date="2026-12-15",
    )
    db.save_state(state)

    reloaded = PocketGuardDB(db_file).load_state()
    assert reloaded.settings.student_name == "Aarav"
    assert reloaded.settings.allowance_day == 31
    assert reloaded.settings.last_allowance_received_date == "2026-12-15"
    assert reloaded.settings.onboarding_complete is True
    assert reloaded.settings.theme_mode == "light"
    assert reloaded.credited_months == ["2026-12"]
    assert len(reloaded.transactions) == 3
    assert get_account_balance(reloaded.transactions, "expense") == 7680
    assert get_account_balance(reloaded.transactions, "emergency") == 2000


def test_pdf_report_generation(tmp_path: Path) -> None:
    state = create_initial_state(date(2026, 12, 1))
    state.settings.student_name = "Priya"
    state.settings.allowance_day = 31
    state.settings.last_allowance_received_date = "2026-12-01"
    state, _, _ = credit_monthly_allowance(state, "2026-12", date(2026, 12, 1))

    # Empty expense table report
    empty_pdf = build_pdf_report_bytes(state, generated_at=datetime(2026, 12, 15, 10, 30))
    assert empty_pdf.startswith(b"%PDF-")
    assert len(empty_pdf) > 1500

    # Populated expense table report
    state = add_expense_transaction(
        state,
        amount=180,
        category="Travel & Metro",
        note="Metro smart card recharge",
        tx_date="2026-12-05",
    )
    state = add_expense_transaction(
        state,
        amount=950,
        category="Books & Study",
        note="Lab manual and stationery",
        tx_date="2026-12-10",
    )
    full_pdf = build_pdf_report_bytes(state, generated_at=datetime(2026, 12, 15, 10, 30))
    assert full_pdf.startswith(b"%PDF-")
    assert len(full_pdf) > len(empty_pdf)

    out_path = tmp_path / "sample-report.pdf"
    out_path.write_bytes(full_pdf)
    assert out_path.exists() and out_path.stat().st_size == len(full_pdf)


def test_ui_screens_and_dialogs_build_cleanly(tmp_path: Path) -> None:
    from flet.controls.context import _context_page
    from flet.messaging.connection import Connection
    from flet.messaging.session import Session
    from flet.pubsub.pubsub_hub import PubSubHub

    from app_ui import PocketGuardApp

    class DummyConn(Connection):
        def __init__(self) -> None:
            super().__init__()
            self.pubsubhub = PubSubHub()

        def send_message(self, message) -> None:  # type: ignore[override]
            pass

    import weakref

    conn = DummyConn()
    sess = Session(conn)
    page = sess.page
    page._dialogs._parent = weakref.ref(page)
    page._overlay._parent = weakref.ref(page)
    _context_page.set(page)

    db = PocketGuardDB(tmp_path / "ui.db")
    state = create_initial_state(date(2026, 12, 1))
    state.settings.onboarding_complete = True
    state, _, _ = credit_monthly_allowance(state, "2026-12", date(2026, 12, 1))
    state = add_expense_transaction(
        state,
        amount=120,
        category="Food & Canteen",
        note="Masala dosa",
        tx_date="2026-12-02",
    )
    db.save_state(state)

    app = PocketGuardApp(page, db)
    for idx in range(4):
        app._switch_tab(idx)

    # Verify all dialogs construct and open cleanly
    for mode in ("expense", "income", "emergency_topup", "emergency_withdraw", "transfer"):
        app._open_transaction_dialog(initial_mode=mode)
        page.pop_dialog()

    app._open_edit_transaction_dialog(state.transactions[0])
    page.pop_dialog()

    app._open_onboarding_dialog()
    page.pop_dialog()

    app._open_date_picker("2026-12-15", lambda _: None, max_date=date.today())
    picker_ctrl = page._dialogs.controls[-1]
    assert picker_ctrl.last_date.date() == date.today()
    page.pop_dialog()

    # Future date rejected by _set_received_date
    assert app._set_received_date("2099-01-01") is False

    app._open_clear_data_confirmation()
    page.pop_dialog()

    app._confirm_or_delete_tx(state.transactions[0])
    page.pop_dialog()

    # Toggle light/dark themes
    import flet as ft

    app._set_theme_mode("light")
    assert page.theme_mode == ft.ThemeMode.LIGHT
    assert db.load_state().settings.theme_mode == "light"
    app._set_theme_mode("dark")
    assert page.theme_mode == ft.ThemeMode.DARK
    assert db.load_state().settings.theme_mode == "dark"

    def collect_text(ctrl, out: list[str]) -> None:
        val = getattr(ctrl, "value", None)
        if isinstance(val, str):
            out.append(val)
        content_val = getattr(ctrl, "content", None)
        if isinstance(content_val, str):
            out.append(content_val)
        elif content_val is not None:
            collect_text(content_val, out)
        for attr in ("controls", "actions"):
            children = getattr(ctrl, attr, None)
            if isinstance(children, list):
                for ch in children:
                    collect_text(ch, out)

    # Confirm Home and Expenses include Safe/day formula note
    for tab_idx in (0, 1):
        app._switch_tab(tab_idx)
        tab_texts: list[str] = []
        for c in app.body_host.controls:
            collect_text(c, tab_texts)
        assert "Safe/day =" in "\n".join(tab_texts)

    # Confirm Home shows overdue banner when received date is > 1 month ago
    assert app._set_received_date("2026-11-01") is True
    app._switch_tab(0)
    overdue_texts: list[str] = []
    for c in app.body_host.controls:
        collect_text(c, overdue_texts)
    overdue_joined = "\n".join(overdue_texts)
    assert "Payday overdue — update Date of Allowance Received?" in overdue_joined
    assert "Safe/day = Expense Balance ÷ 1 day until" in overdue_joined

    # Confirm Settings view contains theme control, Export PDF Report, Clear All Data, and no JSON/install clutter
    app._switch_tab(3)
    settings_texts: list[str] = []
    for c in app.body_host.controls:
        collect_text(c, settings_texts)

    joined = "\n".join(settings_texts)
    assert "App Theme" in joined
    assert "Export PDF Report" in joined
    assert "Clear All Data" in joined
    assert "Date of Allowance Received" in joined
    assert "Export JSON" not in joined
    assert "Import JSON" not in joined
    assert "Install on Android" not in joined
