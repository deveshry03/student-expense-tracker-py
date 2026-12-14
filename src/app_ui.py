from __future__ import annotations

import os
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Callable

import flet as ft

from db import PocketGuardDB, resolve_data_dir
from ledger import (
    CATEGORY_META,
    CURRENCY_PRESETS,
    EXPENSE_CATEGORIES,
    LedgerTransaction,
    StudentSettings,
    TrackerState,
    add_account_credit,
    add_expense_transaction,
    apply_auto_monthly_allowance,
    clamp_allowance_day,
    compute_allowance_split,
    create_initial_state,
    credit_monthly_allowance,
    delete_transaction,
    effective_allowance_day,
    format_date_iso,
    format_display_date,
    format_money,
    format_month_key,
    format_month_label,
    get_account_balance,
    get_category_breakdown,
    get_emergency_streak_months,
    get_monthly_expenses_total,
    get_payday_cycle_info,
    get_safe_daily_spend,
    next_month_key,
    transfer_between_accounts,
    update_transaction,
    withdraw_from_emergency,
)
from pdf_report import build_pdf_report_bytes


@dataclass(frozen=True)
class ThemePalette:
    bg: str
    appbar_bg: str
    nav_bg: str
    nav_indicator: str
    bg_elevated: str
    bg_card: str
    border: str
    text_primary: str
    text_muted: str
    expense_accent: str
    expense_text: str
    expense_pill_bg: str
    expense_hero_start: str
    expense_hero_border: str
    expense_btn_fg: str
    emergency_accent: str
    emergency_text: str
    emergency_pill_bg: str
    emergency_hero_start: str
    emergency_hero_border: str
    emergency_btn_fg: str
    danger_accent: str
    danger_bg: str
    danger_border: str
    danger_text: str
    warn_bg: str
    warn_text: str
    credit_amount: str
    progress_track: str
    toast_bg: str
    toast_fg: str
    toast_err_bg: str
    toast_err_fg: str


DARK_PALETTE = ThemePalette(
    bg="#0B1220",
    appbar_bg="#0E1729",
    nav_bg="#0E1729",
    nav_indicator="#1D3557",
    bg_elevated="#121C2E",
    bg_card="#162238",
    border="#24324D",
    text_primary="#F8FAFC",
    text_muted="#94A3B8",
    expense_accent="#38BDF8",
    expense_text="#7DD3FC",
    expense_pill_bg="#122C44",
    expense_hero_start="#17314A",
    expense_hero_border="#2A587A",
    expense_btn_fg="#06131F",
    emergency_accent="#10B981",
    emergency_text="#6EE7B7",
    emergency_pill_bg="#13352C",
    emergency_hero_start="#123A32",
    emergency_hero_border="#1D5E4B",
    emergency_btn_fg="#041D15",
    danger_accent="#F43F5E",
    danger_bg="#3B1522",
    danger_border="#6E2336",
    danger_text="#FDA4AF",
    warn_bg="#3D2B10",
    warn_text="#FCD34D",
    credit_amount="#34D399",
    progress_track="#1E293B",
    toast_bg="#0F2922",
    toast_fg="#A7F3D0",
    toast_err_bg="#450A0A",
    toast_err_fg="#FEE2E2",
)

LIGHT_PALETTE = ThemePalette(
    bg="#F1F5F9",
    appbar_bg="#FFFFFF",
    nav_bg="#FFFFFF",
    nav_indicator="#E0F2FE",
    bg_elevated="#F8FAFC",
    bg_card="#FFFFFF",
    border="#CBD5E1",
    text_primary="#0F172A",
    text_muted="#475569",
    expense_accent="#0284C7",
    expense_text="#0369A1",
    expense_pill_bg="#E0F2FE",
    expense_hero_start="#E0F2FE",
    expense_hero_border="#7DD3FC",
    expense_btn_fg="#FFFFFF",
    emergency_accent="#059669",
    emergency_text="#047857",
    emergency_pill_bg="#D1FAE5",
    emergency_hero_start="#D1FAE5",
    emergency_hero_border="#6EE7B7",
    emergency_btn_fg="#FFFFFF",
    danger_accent="#E11D48",
    danger_bg="#FFE4E6",
    danger_border="#FDA4AF",
    danger_text="#BE123C",
    warn_bg="#FEF3C7",
    warn_text="#B45309",
    credit_amount="#059669",
    progress_track="#E2E8F0",
    toast_bg="#ECFDF5",
    toast_fg="#065F46",
    toast_err_bg="#FEF2F2",
    toast_err_fg="#991B1B",
)


def _parse_float(raw: str, default: float = 0.0) -> float:
    try:
        val = float((raw or "").strip())
        return max(0.0, val)
    except ValueError:
        return default


def _parse_int(raw: str, default: int = 1) -> int:
    try:
        return int(round(float((raw or "").strip())))
    except ValueError:
        return default


def _tx_emoji(tx: LedgerTransaction) -> str:
    if tx.category in CATEGORY_META:
        return CATEGORY_META[tx.category][1]
    if tx.kind in ("allowance_emergency", "emergency_topup"):
        return "🛡️"
    if tx.kind == "allowance_expense":
        return "🎓"
    if tx.kind == "emergency_withdraw":
        return "🚨"
    if tx.kind in ("transfer_in", "transfer_out"):
        return "🔁"
    return "💰"


def _pill(text: str, bg: str, fg: str, icon: ft.IconData | None = None) -> ft.Container:
    items: list[ft.Control] = []
    if icon is not None:
        items.append(ft.Icon(icon, size=13, color=fg))
    items.append(ft.Text(text, size=11, weight=ft.FontWeight.W_600, color=fg))
    return ft.Container(
        content=ft.Row(items, spacing=4, tight=True),
        bgcolor=bg,
        border_radius=999,
        padding=ft.Padding.symmetric(horizontal=10, vertical=4),
    )


def _recent_month_options(ref: date) -> list[str]:
    months: list[str] = []
    y, m = ref.year, ref.month
    total_start = y * 12 + (m - 1) - 5
    for offset in range(7):
        idx = total_start + offset
        yy, mm = divmod(idx, 12)
        months.append(f"{yy:04d}-{mm + 1:02d}")
    return months


class PocketGuardApp:
    def __init__(self, page: ft.Page, db: PocketGuardDB) -> None:
        self.page = page
        self.db = db
        self.state: TrackerState = db.load_state()
        self.tab_index: int = 0  # 0=Home, 1=Expenses, 2=Emergency, 3=Settings
        self.category_filter: str = "ALL"
        self.search_query: str = ""
        self.manual_allowance_month: str = format_month_key(date.today())

        self.file_picker = ft.FilePicker()

        p = self.p
        self.body_host = ft.Column(spacing=14, expand=True)
        self.header_subtitle = ft.Text(size=12, color=p.text_muted, weight=ft.FontWeight.W_600)
        self.header_title = ft.Text(size=18, weight=ft.FontWeight.BOLD, color=p.text_primary)
        self.streak_badge = _pill("0 mo streak", p.emergency_pill_bg, p.emergency_text, ft.Icons.SHIELD)
        self.theme_toggle_btn = ft.IconButton(
            icon=ft.Icons.LIGHT_MODE if p == DARK_PALETTE else ft.Icons.DARK_MODE,
            icon_color=p.text_muted,
            tooltip="Toggle Dark / Light theme",
            on_click=lambda _: self._toggle_theme(),
        )

        self._setup_page()
        self._apply_theme()
        self._run_auto_allowance_check(silent=False)
        self.render()

        if not self.state.settings.onboarding_complete:
            self._open_onboarding_dialog()

    @property
    def p(self) -> ThemePalette:
        return LIGHT_PALETTE if self.state.settings.theme_mode == "light" else DARK_PALETTE

    def _card(self, content: ft.Control, padding: int = 16) -> ft.Container:
        p = self.p
        return ft.Container(
            content=content,
            bgcolor=p.bg_card,
            border=ft.Border.all(1, p.border),
            border_radius=18,
            padding=padding,
        )

    def _setup_page(self) -> None:
        self.page.title = "PocketGuard — Student Expense Tracker"
        self.page.padding = 0
        self.page.scroll = None

        self.page.appbar = ft.AppBar(
            toolbar_height=64,
            title=ft.Column(
                [self.header_subtitle, self.header_title],
                spacing=1,
                tight=True,
            ),
            actions=[
                self.theme_toggle_btn,
                ft.Container(
                    content=self.streak_badge,
                    padding=ft.Padding.only(right=14),
                ),
            ],
        )

        self.page.navigation_bar = ft.NavigationBar(
            selected_index=self.tab_index,
            on_change=self._on_nav_change,
            destinations=[
                ft.NavigationBarDestination(
                    icon=ft.Icons.HOME_OUTLINED,
                    selected_icon=ft.Icons.HOME,
                    label="Home",
                ),
                ft.NavigationBarDestination(
                    icon=(
                        ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED
                        if hasattr(ft.Icons, "ACCOUNT_BALANCE_WALLET_OUTLINED")
                        else ft.Icons.ACCOUNT_BALANCE_WALLET
                    ),
                    selected_icon=ft.Icons.ACCOUNT_BALANCE_WALLET,
                    label="Expenses",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.SHIELD_OUTLINED,
                    selected_icon=ft.Icons.SHIELD,
                    label="Emergency",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.SETTINGS_OUTLINED,
                    selected_icon=ft.Icons.SETTINGS,
                    label="Settings",
                ),
            ],
        )

        self.page.floating_action_button = ft.FloatingActionButton(
            icon=ft.Icons.ADD,
            tooltip="Quick Add",
            on_click=lambda _: self._open_transaction_dialog(
                initial_mode="emergency_topup" if self.tab_index == 2 else "expense"
            ),
        )

        scroll_wrapper = ft.Container(
            expand=True,
            alignment=ft.Alignment.TOP_CENTER,
            padding=ft.Padding.symmetric(horizontal=14, vertical=12),
            content=ft.Container(
                width=500,
                content=ft.ListView(
                    controls=[self.body_host],
                    spacing=0,
                    padding=ft.Padding.only(bottom=84),
                    expand=True,
                ),
            ),
        )
        self.page.add(scroll_wrapper)

    def _apply_theme(self) -> None:
        p = self.p
        is_light = self.state.settings.theme_mode == "light"
        self.page.theme_mode = ft.ThemeMode.LIGHT if is_light else ft.ThemeMode.DARK
        self.page.bgcolor = p.bg

        if self.page.appbar is not None:
            self.page.appbar.bgcolor = p.appbar_bg
        if self.page.navigation_bar is not None:
            self.page.navigation_bar.bgcolor = p.nav_bg
            self.page.navigation_bar.indicator_color = p.nav_indicator
        if self.page.floating_action_button is not None:
            self.page.floating_action_button.bgcolor = p.expense_accent
            self.page.floating_action_button.foreground_color = p.expense_btn_fg

        self.header_subtitle.color = p.text_muted
        self.header_title.color = p.text_primary
        self.streak_badge.bgcolor = p.emergency_pill_bg
        self.streak_badge.content.controls[0].color = p.emergency_text
        self.streak_badge.content.controls[1].color = p.emergency_text

        self.theme_toggle_btn.icon = ft.Icons.DARK_MODE if is_light else ft.Icons.LIGHT_MODE
        self.theme_toggle_btn.icon_color = p.text_muted
        self.theme_toggle_btn.tooltip = (
            "Switch to Dark theme" if is_light else "Switch to Light theme"
        )

    def _set_theme_mode(self, mode: str) -> None:
        clean_mode = "light" if mode == "light" else "dark"
        if self.state.settings.theme_mode == clean_mode:
            return
        updated_settings = replace(self.state.settings, theme_mode=clean_mode)
        self._persist(
            TrackerState(
                settings=updated_settings,
                transactions=self.state.transactions,
                credited_months=self.state.credited_months,
            )
        )
        self._apply_theme()
        self.render()

    def _toggle_theme(self) -> None:
        next_mode = "light" if self.state.settings.theme_mode != "light" else "dark"
        self._set_theme_mode(next_mode)

    def _persist(self, next_state: TrackerState) -> None:
        self.state = next_state
        self.db.save_state(self.state)

    def _toast(self, message: str, is_error: bool = False) -> None:
        p = self.p
        snack = ft.SnackBar(
            content=ft.Text(
                message,
                color=p.toast_err_fg if is_error else p.toast_fg,
                weight=ft.FontWeight.W_600,
            ),
            bgcolor=p.toast_err_bg if is_error else p.toast_bg,
            duration=3000,
        )
        self.page.show_dialog(snack)

    def _run_auto_allowance_check(self, silent: bool = True) -> None:
        next_state, credited_month, split = apply_auto_monthly_allowance(
            self.state, date.today()
        )
        if credited_month and split is not None:
            self._persist(next_state)
            if not silent:
                sym = self.state.settings.currency_symbol
                self._toast(
                    f"{format_month_label(credited_month)} allowance added: "
                    f"{format_money(split.to_emergency, sym)} saved to Emergency Fund!"
                )

    def _on_nav_change(self, e: ft.ControlEvent) -> None:
        self.tab_index = int(e.control.selected_index)
        self.render()

    def _switch_tab(self, index: int) -> None:
        self.tab_index = index
        if self.page.navigation_bar is not None:
            self.page.navigation_bar.selected_index = index
        self.render()

    def _open_date_picker(
        self,
        initial_iso: str,
        on_picked: Callable[[str], None],
        max_date: date | None = None,
    ) -> None:
        first_dt = datetime(2020, 1, 1)
        last_dt = (
            datetime(max_date.year, max_date.month, max_date.day)
            if max_date is not None
            else datetime(2035, 12, 31)
        )
        try:
            init_dt = (
                datetime.fromisoformat(initial_iso) if initial_iso else datetime.now()
            )
        except ValueError:
            init_dt = datetime.now()
        init_dt = max(first_dt, min(last_dt, init_dt))

        def handle_change(e: ft.ControlEvent) -> None:
            val = e.control.value
            if val is not None:
                picked_date = val.date() if isinstance(val, datetime) else val
                if max_date is not None and picked_date > max_date:
                    self._toast("Future dates cannot be selected.", is_error=True)
                    return
                on_picked(format_date_iso(picked_date))

        picker = ft.DatePicker(
            value=init_dt,
            first_date=first_dt,
            last_date=last_dt,
            on_change=handle_change,
        )
        self.page.show_dialog(picker)

    def _set_received_date(self, iso: str) -> bool:
        try:
            parsed = date.fromisoformat(iso)
        except ValueError:
            return False
        if parsed > date.today():
            self._toast("Date of Allowance Received cannot be in the future.", is_error=True)
            return False
        updated_settings = replace(
            self.state.settings, last_allowance_received_date=iso
        )
        self._persist(
            TrackerState(
                settings=updated_settings,
                transactions=self.state.transactions,
                credited_months=self.state.credited_months,
            )
        )
        self._toast(f"Date of Allowance Received set to {format_display_date(iso)}")
        return True

    # ------------------------------------------------------------------
    # Render Dispatcher
    # ------------------------------------------------------------------
    def render(self) -> None:
        self._apply_theme()
        s = self.state.settings
        streak = get_emergency_streak_months(self.state.transactions)
        self.header_subtitle.value = f"{s.student_name}'s Student Wallet"
        titles = [
            "PocketGuard",
            "Account 1 • Expenses",
            "Account 2 • Emergency Fund",
            "Settings",
        ]
        self.header_title.value = titles[self.tab_index]
        self.streak_badge.content.controls[1].value = f"{streak} mo streak"

        if self.page.floating_action_button is not None:
            self.page.floating_action_button.visible = self.tab_index != 3

        self.body_host.controls.clear()
        if self.tab_index == 0:
            self.body_host.controls.extend(self._build_home_view())
        elif self.tab_index == 1:
            self.body_host.controls.extend(self._build_expenses_view())
        elif self.tab_index == 2:
            self.body_host.controls.extend(self._build_emergency_view())
        else:
            self.body_host.controls.extend(self._build_settings_view())

        self.page.update()

    # ------------------------------------------------------------------
    # Shared Transaction Row Builder
    # ------------------------------------------------------------------
    def _build_transaction_rows(
        self,
        transactions: list[LedgerTransaction],
        *,
        empty_message: str,
        show_account_badge: bool = True,
        allow_edit: bool = True,
    ) -> ft.Control:
        p = self.p
        if not transactions:
            return ft.Container(
                padding=ft.Padding.symmetric(vertical=20, horizontal=8),
                alignment=ft.Alignment.CENTER,
                content=ft.Text(
                    empty_message,
                    color=p.text_muted,
                    size=13,
                    text_align=ft.TextAlign.CENTER,
                ),
            )

        sym = self.state.settings.currency_symbol
        rows: list[ft.Control] = []
        for idx, tx in enumerate(transactions):
            is_credit = tx.direction == "credit"
            amount_color = p.credit_amount if is_credit else p.text_primary
            sign = "+" if is_credit else "-"

            meta_controls: list[ft.Control] = [
                ft.Text(tx.date, size=11, color=p.text_muted),
                ft.Text("•", size=11, color=p.text_muted),
                ft.Text(tx.category, size=11, color=p.text_muted),
            ]
            if show_account_badge:
                meta_controls.append(
                    _pill(
                        "Emergency" if tx.account == "emergency" else "Expense",
                        p.emergency_pill_bg if tx.account == "emergency" else p.expense_pill_bg,
                        p.emergency_text if tx.account == "emergency" else p.expense_text,
                    )
                )

            action_buttons: list[ft.Control] = [
                ft.Text(
                    f"{sign}{format_money(tx.amount, sym)}",
                    size=14,
                    weight=ft.FontWeight.BOLD,
                    color=amount_color,
                )
            ]
            if allow_edit and tx.group_id is None and tx.kind in (
                "expense",
                "income",
                "emergency_topup",
                "opening_balance",
            ):
                action_buttons.append(
                    ft.IconButton(
                        icon=ft.Icons.EDIT,
                        icon_size=16,
                        icon_color=p.text_muted,
                        tooltip="Edit transaction",
                        on_click=lambda _, t=tx: self._open_edit_transaction_dialog(t),
                    )
                )
            action_buttons.append(
                ft.IconButton(
                    icon=ft.Icons.DELETE,
                    icon_size=16,
                    icon_color=p.text_muted,
                    tooltip="Delete transaction",
                    on_click=lambda _, t=tx: self._confirm_or_delete_tx(t),
                )
            )

            row_ctrl = ft.Container(
                padding=ft.Padding.symmetric(vertical=8),
                border=(
                    ft.Border.only(bottom=ft.BorderSide(1, p.border))
                    if idx < len(transactions) - 1
                    else None
                ),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Row(
                            spacing=10,
                            expand=True,
                            controls=[
                                ft.Container(
                                    width=38,
                                    height=38,
                                    border_radius=12,
                                    bgcolor=p.bg_elevated,
                                    border=ft.Border.all(1, p.border),
                                    alignment=ft.Alignment.CENTER,
                                    content=ft.Text(_tx_emoji(tx), size=17),
                                ),
                                ft.Column(
                                    spacing=3,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            tx.note,
                                            size=14,
                                            weight=ft.FontWeight.W_600,
                                            color=p.text_primary,
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Row(
                                            meta_controls,
                                            spacing=5,
                                            wrap=True,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        ft.Row(action_buttons, spacing=0, tight=True),
                    ],
                ),
            )
            rows.append(row_ctrl)

        return ft.Column(rows, spacing=0)

    def _confirm_or_delete_tx(self, tx: LedgerTransaction) -> None:
        p = self.p
        sym = self.state.settings.currency_symbol
        if tx.group_id is not None:
            title = "Delete Linked Entry?"
            msg = (
                "This entry is part of a monthly allowance split. Deleting it will remove both "
                "Expense and Emergency entries for that month."
                if tx.cycle_month
                else "This entry is part of an account transfer. Both linked entries will be removed."
            )
        else:
            title = "Delete Transaction?"
            msg = (
                f"Remove '{tx.note}' ({format_money(tx.amount, sym)}) on {tx.date}? "
                "This cannot be undone."
            )

        def confirm(_: ft.ControlEvent) -> None:
            self.page.pop_dialog()
            self._persist(delete_transaction(self.state, tx.id))
            self._toast("Transaction deleted.")
            self.render()

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=p.bg_card,
            title=ft.Text(title, color=p.text_primary),
            content=ft.Text(msg, color=p.text_muted, size=13),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: self.page.pop_dialog()),
                ft.Button(
                    "Delete",
                    bgcolor=p.danger_accent,
                    color="#FFFFFF",
                    on_click=confirm,
                ),
            ],
        )
        self.page.show_dialog(dlg)

    # ------------------------------------------------------------------
    # Tab 0: Home Dashboard
    # ------------------------------------------------------------------
    def _build_home_view(self) -> list[ft.Control]:
        p = self.p
        today = date.today()
        current_month = format_month_key(today)
        s = self.state.settings
        sym = s.currency_symbol

        expense_bal = get_account_balance(self.state.transactions, "expense")
        emergency_bal = get_account_balance(self.state.transactions, "emergency")
        cycle = get_payday_cycle_info(
            s.allowance_day, s.last_allowance_received_date, today
        )
        days_until_next = cycle.days_remaining
        next_allowance_dt = cycle.next_payday
        next_payday_label = format_display_date(format_date_iso(next_allowance_dt))
        day_word = "day" if days_until_next == 1 else "days"
        safe_daily = get_safe_daily_spend(
            expense_bal,
            today,
            allowance_day=s.allowance_day,
            last_allowance_received_date=s.last_allowance_received_date,
        )
        monthly_spent = get_monthly_expenses_total(self.state.transactions, current_month)
        breakdown = get_category_breakdown(self.state.transactions, current_month)
        split = compute_allowance_split(s)

        goal = max(0.0, s.emergency_goal)
        emg_pct = min(100, round((emergency_bal / goal) * 100)) if goal > 0 else 0
        is_credited = current_month in self.state.credited_months
        eff_day = effective_allowance_day(today.year, today.month, s.allowance_day)
        due_label = (
            f"Due day {eff_day} (month-end)"
            if eff_day < s.allowance_day
            else f"Due day {eff_day}"
        )

        # Dual Account Hero Cards
        expense_card = ft.Container(
            expand=True,
            border_radius=18,
            padding=14,
            ink=True,
            on_click=lambda _: self._switch_tab(1),
            border=ft.Border.all(1, p.expense_hero_border),
            gradient=ft.LinearGradient(
                begin=ft.Alignment.TOP_LEFT,
                end=ft.Alignment.BOTTOM_RIGHT,
                colors=[p.expense_hero_start, p.bg_card],
            ),
            content=ft.Column(
                spacing=6,
                controls=[
                    _pill(
                        "Account 1",
                        p.expense_pill_bg,
                        p.expense_text,
                        ft.Icons.ACCOUNT_BALANCE_WALLET,
                    ),
                    ft.Text("Expense Balance", size=12, color=p.text_muted),
                    ft.Text(
                        format_money(expense_bal, sym),
                        size=21,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    ft.Text(
                        f"Safe/day: {format_money(safe_daily, sym)}",
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=p.expense_text,
                    ),
                    ft.Text(
                        f"Payday overdue • 1d clamp"
                        if cycle.is_overdue
                        else f"÷ {days_until_next}d until {next_allowance_dt.strftime('%d %b')}",
                        size=11,
                        color=p.warn_text if cycle.is_overdue else p.text_muted,
                    ),
                ],
            ),
        )

        emergency_card = ft.Container(
            expand=True,
            border_radius=18,
            padding=14,
            ink=True,
            on_click=lambda _: self._switch_tab(2),
            border=ft.Border.all(1, p.emergency_hero_border),
            gradient=ft.LinearGradient(
                begin=ft.Alignment.TOP_LEFT,
                end=ft.Alignment.BOTTOM_RIGHT,
                colors=[p.emergency_hero_start, p.bg_card],
            ),
            content=ft.Column(
                spacing=6,
                controls=[
                    _pill("Account 2", p.emergency_pill_bg, p.emergency_text, ft.Icons.SHIELD),
                    ft.Text("Emergency Fund", size=12, color=p.text_muted),
                    ft.Text(
                        format_money(emergency_bal, sym),
                        size=21,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    ft.Text(
                        f"{emg_pct}% of {format_money(goal, sym)} goal",
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=p.emergency_text,
                    ),
                    ft.Text(
                        f"Next auto-save: {next_allowance_dt.strftime('%d %b')}",
                        size=11,
                        color=p.text_muted,
                    ),
                ],
            ),
        )

        hero_row = ft.Row([expense_card, emergency_card], spacing=10)

        # Monthly Allowance & Safe/Day Formula Banner
        allowance_controls: list[ft.Control] = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.CALENDAR_MONTH, size=18, color=p.emergency_accent),
                            ft.Text(
                                f"{format_month_label(current_month)} Allowance",
                                size=14,
                                weight=ft.FontWeight.BOLD,
                                color=p.text_primary,
                            ),
                        ],
                    ),
                    _pill(
                        "Credited" if is_credited else due_label,
                        p.emergency_pill_bg if is_credited else p.warn_bg,
                        p.emergency_text if is_credited else p.warn_text,
                    ),
                ],
            ),
            ft.Text(
                f"Monthly {format_money(split.total_allowance, sym)} splits into "
                f"{format_money(split.to_expense, sym)} for expenses and "
                f"{format_money(split.to_emergency, sym)} for Emergency Fund.",
                size=13,
                color=p.text_muted,
            ),
            ft.Container(
                bgcolor=p.bg_elevated,
                border=ft.Border.all(1, p.border),
                border_radius=10,
                padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                content=ft.Row(
                    spacing=6,
                    controls=[
                        ft.Icon(ft.Icons.INFO_OUTLINE, size=15, color=p.expense_accent),
                        ft.Text(
                            f"Safe/day = Expense Balance ÷ {days_until_next} {day_word} until {next_payday_label}",
                            size=11,
                            color=p.text_muted,
                            expand=True,
                        ),
                    ],
                ),
            ),
        ]
        if s.last_allowance_received_date:
            allowance_controls.append(
                ft.Text(
                    f"Last allowance received: {format_display_date(s.last_allowance_received_date)}",
                    size=12,
                    color=p.expense_text,
                )
            )
        if not is_credited:
            allowance_controls.append(
                ft.Button(
                    f"Deposit {format_month_label(current_month)} Allowance Now",
                    icon=ft.Icons.CHECK_CIRCLE,
                    bgcolor=p.emergency_accent,
                    color=p.emergency_btn_fg,
                    width=480,
                    on_click=lambda _: self._deposit_month(current_month),
                )
            )

        allowance_card = self._card(ft.Column(allowance_controls, spacing=10))

        # Quick Actions
        def quick_btn(label: str, icon: ft.IconData, color: str, mode: str) -> ft.Container:
            return ft.Container(
                expand=True,
                bgcolor=p.bg_card,
                border=ft.Border.all(1, p.border),
                border_radius=14,
                padding=ft.Padding.symmetric(vertical=12, horizontal=6),
                ink=True,
                on_click=lambda _, m=mode: self._open_transaction_dialog(initial_mode=m),
                content=ft.Column(
                    spacing=5,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(icon, size=20, color=color),
                        ft.Text(label, size=12, weight=ft.FontWeight.W_600, color=p.text_primary),
                    ],
                ),
            )

        quick_row = ft.Row(
            [
                quick_btn("Log Expense", ft.Icons.RECEIPT_LONG, p.expense_accent, "expense"),
                quick_btn("+ Emergency", ft.Icons.SHIELD, p.emergency_accent, "emergency_topup"),
                quick_btn("Transfer", ft.Icons.SWAP_HORIZ, "#8B5CF6", "transfer"),
            ],
            spacing=8,
        )

        # Spending Snapshot
        snap_items: list[ft.Control] = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text(
                        "This Month's Spending",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    ft.Text(
                        format_money(monthly_spent, sym),
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=p.expense_accent,
                    ),
                ],
            )
        ]
        if not breakdown:
            snap_items.append(
                ft.Text(
                    f"No expenses logged in {format_month_label(current_month)} yet. Tap + to add one.",
                    size=13,
                    color=p.text_muted,
                )
            )
        else:
            for item in breakdown[:4]:
                snap_items.append(
                    ft.Column(
                        spacing=4,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        f"{item.emoji} {item.category}",
                                        size=12,
                                        color=p.text_primary,
                                    ),
                                    ft.Text(
                                        f"{format_money(item.amount, sym)} ({item.percent}%)",
                                        size=12,
                                        weight=ft.FontWeight.W_600,
                                        color=p.text_primary,
                                    ),
                                ],
                            ),
                            ft.ProgressBar(
                                value=item.percent / 100.0,
                                color=item.color,
                                bgcolor=p.progress_track,
                                bar_height=7,
                                border_radius=999,
                            ),
                        ],
                    )
                )

        spending_card = self._card(ft.Column(snap_items, spacing=10))

        # Recent Activity
        recent_card = self._card(
            ft.Column(
                spacing=6,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text(
                                "Recent Activity",
                                size=14,
                                weight=ft.FontWeight.BOLD,
                                color=p.text_primary,
                            ),
                            ft.Text(
                                f"{len(self.state.transactions)} total",
                                size=12,
                                color=p.text_muted,
                            ),
                        ],
                    ),
                    self._build_transaction_rows(
                        self.state.transactions[:6],
                        empty_message="No activity yet. Deposit your monthly allowance or add an expense!",
                    ),
                ],
            )
        )

        def on_overdue_date_picked(iso: str) -> None:
            if self._set_received_date(iso):
                self.render()

        overdue_banner = ft.Container(
            bgcolor=p.warn_bg,
            border=ft.Border.all(1, p.warn_text),
            border_radius=14,
            padding=ft.Padding.symmetric(horizontal=12, vertical=10),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                spacing=8,
                controls=[
                    ft.Row(
                        spacing=8,
                        expand=True,
                        controls=[
                            ft.Icon(ft.Icons.WARNING_AMBER, size=18, color=p.warn_text),
                            ft.Text(
                                "Payday overdue — update Date of Allowance Received?",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=p.warn_text,
                                expand=True,
                            ),
                        ],
                    ),
                    ft.TextButton(
                        "Update",
                        style=ft.ButtonStyle(color=p.warn_text),
                        on_click=lambda _: self._open_date_picker(
                            s.last_allowance_received_date,
                            on_overdue_date_picked,
                            max_date=today,
                        ),
                    ),
                ],
            ),
        )

        return [
            hero_row,
            *([overdue_banner] if cycle.is_overdue else []),
            allowance_card,
            quick_row,
            spending_card,
            recent_card,
        ]

    # ------------------------------------------------------------------
    # Tab 1: Expenses (Add / Edit / Delete)
    # ------------------------------------------------------------------
    def _build_expenses_view(self) -> list[ft.Control]:
        p = self.p
        today = date.today()
        s = self.state.settings
        sym = s.currency_symbol
        expense_bal = get_account_balance(self.state.transactions, "expense")
        cycle = get_payday_cycle_info(
            s.allowance_day, s.last_allowance_received_date, today
        )
        days_until_next = cycle.days_remaining
        next_allowance_dt = cycle.next_payday
        next_payday_label = format_display_date(format_date_iso(next_allowance_dt))
        day_word = "day" if days_until_next == 1 else "days"
        safe_daily = get_safe_daily_spend(
            expense_bal,
            today,
            allowance_day=s.allowance_day,
            last_allowance_received_date=s.last_allowance_received_date,
        )

        hero = ft.Container(
            border_radius=18,
            padding=16,
            border=ft.Border.all(1, p.expense_hero_border),
            gradient=ft.LinearGradient(
                begin=ft.Alignment.TOP_LEFT,
                end=ft.Alignment.BOTTOM_RIGHT,
                colors=[p.expense_hero_start, p.bg_card],
            ),
            content=ft.Column(
                spacing=10,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            _pill("Account 1 • Expense Account", p.expense_pill_bg, p.expense_text),
                            ft.Text(
                                f"{format_money(safe_daily, sym)}/day left",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=p.expense_text,
                            ),
                        ],
                    ),
                    ft.Text(
                        format_money(expense_bal, sym),
                        size=28,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    ft.Text(
                        f"Safe/day = Expense Balance ÷ {days_until_next} {day_word} until {next_payday_label}",
                        size=11,
                        color=p.text_muted,
                    ),
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Button(
                                "+ Add Expense",
                                expand=True,
                                bgcolor=p.expense_accent,
                                color=p.expense_btn_fg,
                                on_click=lambda _: self._open_transaction_dialog("expense"),
                            ),
                            ft.OutlinedButton(
                                "+ Extra Income",
                                expand=True,
                                style=ft.ButtonStyle(color=p.text_primary),
                                on_click=lambda _: self._open_transaction_dialog("income"),
                            ),
                        ],
                    ),
                ],
            ),
        )

        def on_search_change(e: ft.ControlEvent) -> None:
            self.search_query = e.control.value or ""
            self.render()

        def set_filter(cat: str) -> None:
            self.category_filter = cat
            self.render()

        chips: list[ft.Control] = [
            ft.Container(
                padding=ft.Padding.symmetric(horizontal=12, vertical=7),
                border_radius=12,
                bgcolor=p.expense_pill_bg if self.category_filter == "ALL" else p.bg_elevated,
                border=ft.Border.all(
                    1, p.expense_accent if self.category_filter == "ALL" else p.border
                ),
                ink=True,
                on_click=lambda _: set_filter("ALL"),
                content=ft.Text("All", size=12, weight=ft.FontWeight.W_600, color=p.text_primary),
            )
        ]
        for cat_name, _, emoji in EXPENSE_CATEGORIES:
            selected = self.category_filter == cat_name
            chips.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=12, vertical=7),
                    border_radius=12,
                    bgcolor=p.expense_pill_bg if selected else p.bg_elevated,
                    border=ft.Border.all(1, p.expense_accent if selected else p.border),
                    ink=True,
                    on_click=lambda _, c=cat_name: set_filter(c),
                    content=ft.Text(
                        f"{emoji} {cat_name}",
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=p.text_primary,
                    ),
                )
            )

        filter_card = self._card(
            ft.Column(
                spacing=10,
                controls=[
                    ft.TextField(
                        value=self.search_query,
                        hint_text="Search expenses by note or category...",
                        prefix_icon=ft.Icons.SEARCH,
                        bgcolor=p.bg_elevated,
                        border_color=p.border,
                        border_radius=12,
                        text_size=14,
                        on_submit=on_search_change,
                        on_change=self._on_live_search_update,
                    ),
                    ft.Row(chips, spacing=6, scroll=ft.ScrollMode.AUTO),
                ],
            )
        )

        q = self.search_query.strip().lower()
        filtered = [
            tx
            for tx in self.state.transactions
            if tx.account == "expense"
            and (self.category_filter == "ALL" or tx.category == self.category_filter)
            and (not q or q in tx.note.lower() or q in tx.category.lower())
        ]

        ledger_card = self._card(
            ft.Column(
                spacing=6,
                controls=[
                    ft.Text(
                        f"Expense Account Ledger ({len(filtered)})",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    self._build_transaction_rows(
                        filtered,
                        empty_message="No matching transactions in your Expense Account.",
                        show_account_badge=False,
                    ),
                ],
            )
        )

        return [hero, filter_card, ledger_card]

    def _on_live_search_update(self, e: ft.ControlEvent) -> None:
        p = self.p
        self.search_query = e.control.value or ""
        if len(self.body_host.controls) >= 3:
            q = self.search_query.strip().lower()
            filtered = [
                tx
                for tx in self.state.transactions
                if tx.account == "expense"
                and (self.category_filter == "ALL" or tx.category == self.category_filter)
                and (not q or q in tx.note.lower() or q in tx.category.lower())
            ]
            self.body_host.controls[2] = self._card(
                ft.Column(
                    spacing=6,
                    controls=[
                        ft.Text(
                            f"Expense Account Ledger ({len(filtered)})",
                            size=14,
                            weight=ft.FontWeight.BOLD,
                            color=p.text_primary,
                        ),
                        self._build_transaction_rows(
                            filtered,
                            empty_message="No matching transactions in your Expense Account.",
                            show_account_badge=False,
                        ),
                    ],
                )
            )
            self.body_host.update()

    # ------------------------------------------------------------------
    # Tab 2: Emergency Fund Tracker
    # ------------------------------------------------------------------
    def _build_emergency_view(self) -> list[ft.Control]:
        p = self.p
        s = self.state.settings
        sym = s.currency_symbol
        emergency_bal = get_account_balance(self.state.transactions, "emergency")
        streak = get_emergency_streak_months(self.state.transactions)
        goal = max(0.0, s.emergency_goal)
        pct = min(100, round((emergency_bal / goal) * 100)) if goal > 0 else 0
        split = compute_allowance_split(s)

        hero = ft.Container(
            border_radius=18,
            padding=16,
            border=ft.Border.all(1, p.emergency_hero_border),
            gradient=ft.LinearGradient(
                begin=ft.Alignment.TOP_LEFT,
                end=ft.Alignment.BOTTOM_RIGHT,
                colors=[p.emergency_hero_start, p.bg_card],
            ),
            content=ft.Column(
                spacing=10,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            _pill(
                                "Account 2 • Emergency Vault",
                                p.emergency_pill_bg,
                                p.emergency_text,
                            ),
                            ft.Text(
                                f"{streak} {'month' if streak == 1 else 'months'} saved",
                                size=12,
                                weight=ft.FontWeight.BOLD,
                                color=p.emergency_text,
                            ),
                        ],
                    ),
                    ft.Text(
                        format_money(emergency_bal, sym),
                        size=28,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    ft.Column(
                        spacing=5,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        f"Goal: {format_money(goal, sym)}",
                                        size=12,
                                        color=p.text_muted,
                                    ),
                                    ft.Text(
                                        f"{pct}%",
                                        size=12,
                                        weight=ft.FontWeight.BOLD,
                                        color=p.emergency_text,
                                    ),
                                ],
                            ),
                            ft.ProgressBar(
                                value=pct / 100.0,
                                color=p.emergency_accent,
                                bgcolor=p.progress_track,
                                bar_height=9,
                                border_radius=999,
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Button(
                                "+ Top Up",
                                expand=True,
                                bgcolor=p.emergency_accent,
                                color=p.emergency_btn_fg,
                                on_click=lambda _: self._open_transaction_dialog("emergency_topup"),
                            ),
                            ft.Button(
                                "Withdraw",
                                expand=True,
                                bgcolor=p.danger_bg,
                                color=p.danger_text,
                                on_click=lambda _: self._open_transaction_dialog(
                                    "emergency_withdraw"
                                ),
                            ),
                        ],
                    ),
                ],
            ),
        )

        months = _recent_month_options(date.today())
        if self.manual_allowance_month not in months:
            months.append(self.manual_allowance_month)
            months.sort()

        already_credited = self.manual_allowance_month in self.state.credited_months

        def on_month_select(e: ft.ControlEvent) -> None:
            if e.control.value:
                self.manual_allowance_month = e.control.value
                self.render()

        day_desc = (
            f"day {s.allowance_day} (last day in shorter months)"
            if s.allowance_day > 28
            else f"day {s.allowance_day}"
        )

        auto_save_card = self._card(
            ft.Column(
                spacing=10,
                controls=[
                    ft.Text(
                        "Monthly Allowance Auto-Save",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    ft.Text(
                        f"Every month on {day_desc}, {format_money(split.to_emergency, sym)} "
                        f"from your {format_money(split.total_allowance, sym)} allowance goes "
                        f"automatically into this Emergency Fund.",
                        size=13,
                        color=p.text_muted,
                    ),
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Dropdown(
                                expand=True,
                                value=self.manual_allowance_month,
                                bgcolor=p.bg_elevated,
                                border_color=p.border,
                                border_radius=12,
                                options=[
                                    ft.dropdown.Option(
                                        key=m, text=f"{format_month_label(m)} ({m})"
                                    )
                                    for m in months
                                ],
                                on_select=on_month_select,
                            ),
                            ft.Button(
                                "Credited" if already_credited else "Credit Month",
                                disabled=already_credited,
                                bgcolor=p.emergency_accent,
                                color=p.emergency_btn_fg,
                                on_click=lambda _: self._deposit_month(
                                    self.manual_allowance_month
                                ),
                            ),
                        ],
                    ),
                ],
            )
        )

        emg_tx = [tx for tx in self.state.transactions if tx.account == "emergency"]
        history_card = self._card(
            ft.Column(
                spacing=6,
                controls=[
                    ft.Text(
                        f"Emergency Fund History ({len(emg_tx)})",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    self._build_transaction_rows(
                        emg_tx,
                        empty_message="No emergency fund transactions yet. Credit your monthly allowance to start!",
                        show_account_badge=False,
                    ),
                ],
            )
        )

        return [hero, auto_save_card, history_card]

    # ------------------------------------------------------------------
    # Tab 3: Clean Settings + App Theme + DatePicker + PDF Export + Clear Confirm
    # ------------------------------------------------------------------
    def _build_settings_view(self) -> list[ft.Control]:
        p = self.p
        s = self.state.settings
        sym = s.currency_symbol
        is_light = s.theme_mode == "light"

        # App Theme Card
        dark_choice = ft.Container(
            expand=True,
            padding=ft.Padding.symmetric(vertical=11, horizontal=12),
            border_radius=12,
            bgcolor=p.expense_pill_bg if not is_light else p.bg_elevated,
            border=ft.Border.all(1, p.expense_accent if not is_light else p.border),
            ink=True,
            on_click=lambda _: self._set_theme_mode("dark"),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.CENTER,
                spacing=6,
                controls=[
                    ft.Icon(
                        ft.Icons.DARK_MODE,
                        size=17,
                        color=p.expense_accent if not is_light else p.text_muted,
                    ),
                    ft.Text("Dark", size=13, weight=ft.FontWeight.W_600, color=p.text_primary),
                ],
            ),
        )
        light_choice = ft.Container(
            expand=True,
            padding=ft.Padding.symmetric(vertical=11, horizontal=12),
            border_radius=12,
            bgcolor=p.expense_pill_bg if is_light else p.bg_elevated,
            border=ft.Border.all(1, p.expense_accent if is_light else p.border),
            ink=True,
            on_click=lambda _: self._set_theme_mode("light"),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.CENTER,
                spacing=6,
                controls=[
                    ft.Icon(
                        ft.Icons.LIGHT_MODE,
                        size=17,
                        color=p.expense_accent if is_light else p.text_muted,
                    ),
                    ft.Text("Light", size=13, weight=ft.FontWeight.W_600, color=p.text_primary),
                ],
            ),
        )

        theme_card = self._card(
            ft.Column(
                spacing=10,
                controls=[
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.PALETTE, size=19, color=p.expense_accent),
                            ft.Text(
                                "App Theme",
                                size=15,
                                weight=ft.FontWeight.BOLD,
                                color=p.text_primary,
                            ),
                        ],
                    ),
                    ft.Row([dark_choice, light_choice], spacing=8),
                ],
            )
        )

        # Student & Allowance Rules Card
        name_tf = ft.TextField(
            label="Student Name",
            value=s.student_name,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
        )

        currency_dd = ft.Dropdown(
            label="Currency",
            value=s.currency_code,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
            options=[
                ft.dropdown.Option(key=code, text=label) for code, _, label in CURRENCY_PRESETS
            ],
        )

        allowance_tf = ft.TextField(
            label=f"Monthly Allowance ({sym})",
            value=f"{s.monthly_allowance:g}",
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
        )

        day_tf = ft.TextField(
            label="Allowance Day (1–31)",
            value=str(s.allowance_day),
            helper="Shorter months use last day",
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
        )

        split_mode_state = {"mode": s.emergency_split_mode}
        split_val_tf = ft.TextField(
            label=(
                "Emergency Split (%)"
                if s.emergency_split_mode == "percent"
                else f"Emergency Split ({sym})"
            ),
            value=f"{s.emergency_split_value:g}",
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
        )

        fixed_chip = ft.Container(
            expand=True,
            padding=ft.Padding.symmetric(vertical=10, horizontal=12),
            border_radius=12,
            alignment=ft.Alignment.CENTER,
            bgcolor=p.expense_pill_bg if s.emergency_split_mode == "fixed" else p.bg_elevated,
            border=ft.Border.all(
                1, p.expense_accent if s.emergency_split_mode == "fixed" else p.border
            ),
            ink=True,
            content=ft.Text(
                f"Fixed ({sym})", size=13, weight=ft.FontWeight.W_600, color=p.text_primary
            ),
        )
        pct_chip = ft.Container(
            expand=True,
            padding=ft.Padding.symmetric(vertical=10, horizontal=12),
            border_radius=12,
            alignment=ft.Alignment.CENTER,
            bgcolor=p.expense_pill_bg if s.emergency_split_mode == "percent" else p.bg_elevated,
            border=ft.Border.all(
                1, p.expense_accent if s.emergency_split_mode == "percent" else p.border
            ),
            ink=True,
            content=ft.Text(
                "Percentage (%)", size=13, weight=ft.FontWeight.W_600, color=p.text_primary
            ),
        )

        def set_split_mode(mode: str) -> None:
            split_mode_state["mode"] = mode
            fixed_chip.bgcolor = p.expense_pill_bg if mode == "fixed" else p.bg_elevated
            fixed_chip.border = ft.Border.all(
                1, p.expense_accent if mode == "fixed" else p.border
            )
            pct_chip.bgcolor = p.expense_pill_bg if mode == "percent" else p.bg_elevated
            pct_chip.border = ft.Border.all(
                1, p.expense_accent if mode == "percent" else p.border
            )
            split_val_tf.label = (
                "Emergency Split (%)" if mode == "percent" else f"Emergency Split ({sym})"
            )
            self.page.update()

        fixed_chip.on_click = lambda _: set_split_mode("fixed")
        pct_chip.on_click = lambda _: set_split_mode("percent")

        goal_tf = ft.TextField(
            label=f"Emergency Fund Goal ({sym})",
            value=f"{s.emergency_goal:g}",
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
        )

        received_date_state = {"date": s.last_allowance_received_date}
        received_date_text = ft.Text(
            format_display_date(s.last_allowance_received_date)
            if s.last_allowance_received_date
            else "Select Date of Allowance Received",
            size=13,
            color=p.text_primary if s.last_allowance_received_date else p.text_muted,
        )

        def on_received_date_picked(iso: str) -> None:
            if not self._set_received_date(iso):
                return
            received_date_state["date"] = iso
            received_date_text.value = format_display_date(iso)
            received_date_text.color = p.text_primary
            self.page.update()

        def clear_received_date(_: ft.ControlEvent) -> None:
            if not received_date_state["date"]:
                return

            def do_clear(__: ft.ControlEvent) -> None:
                self.page.pop_dialog()
                received_date_state["date"] = ""
                received_date_text.value = "Select Date of Allowance Received"
                received_date_text.color = p.text_muted
                updated_settings = replace(
                    self.state.settings, last_allowance_received_date=""
                )
                self._persist(
                    TrackerState(
                        settings=updated_settings,
                        transactions=self.state.transactions,
                        credited_months=self.state.credited_months,
                    )
                )
                self._toast("Date of Allowance Received cleared.")
                self.page.update()

            dlg = ft.AlertDialog(
                modal=True,
                bgcolor=p.bg_card,
                title=ft.Text("Clear Allowance Received Date?", color=p.text_primary),
                content=ft.Text(
                    "Remove the recorded Date of Allowance Received?",
                    color=p.text_muted,
                    size=13,
                ),
                actions=[
                    ft.TextButton("Cancel", on_click=lambda _: self.page.pop_dialog()),
                    ft.Button(
                        "Clear Date",
                        bgcolor=p.danger_accent,
                        color="#FFFFFF",
                        on_click=do_clear,
                    ),
                ],
            )
            self.page.show_dialog(dlg)

        auto_credit_cb = ft.Checkbox(
            label="Automatically deposit monthly allowance on payday",
            value=s.auto_credit_allowance,
            active_color=p.emergency_accent,
        )

        def save_rules(_: ft.ControlEvent) -> None:
            raw_day = _parse_int(day_tf.value or "1", default=s.allowance_day)
            clamped_day = clamp_allowance_day(raw_day)
            day_tf.value = str(clamped_day)

            selected_code = currency_dd.value or "INR"
            found = next(
                (c for c in CURRENCY_PRESETS if c[0] == selected_code),
                CURRENCY_PRESETS[0],
            )
            new_settings = replace(
                self.state.settings,
                student_name=(name_tf.value or "").strip() or "Student",
                currency_code=found[0],
                currency_symbol=found[1],
                monthly_allowance=_parse_float(allowance_tf.value or "0"),
                allowance_day=clamped_day,
                emergency_split_mode=split_mode_state["mode"],
                emergency_split_value=_parse_float(split_val_tf.value or "0"),
                emergency_goal=_parse_float(goal_tf.value or "0"),
                last_allowance_received_date=received_date_state["date"],
                auto_credit_allowance=bool(auto_credit_cb.value),
            )
            self._persist(
                TrackerState(
                    settings=new_settings,
                    transactions=self.state.transactions,
                    credited_months=self.state.credited_months,
                )
            )
            self._run_auto_allowance_check(silent=True)
            self._toast("Student & Allowance rules saved.")
            self.render()

        rules_card = self._card(
            ft.Column(
                spacing=12,
                controls=[
                    ft.Text(
                        "Student & Allowance Rules",
                        size=15,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    ft.Row([name_tf, currency_dd], spacing=10),
                    ft.Row([allowance_tf, day_tf], spacing=10),
                    ft.Column(
                        spacing=6,
                        controls=[
                            ft.Text(
                                "Date of Allowance Received",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=p.text_muted,
                            ),
                            ft.Row(
                                spacing=8,
                                controls=[
                                    ft.Container(
                                        expand=True,
                                        bgcolor=p.bg_elevated,
                                        border=ft.Border.all(1, p.border),
                                        border_radius=12,
                                        padding=ft.Padding.symmetric(
                                            horizontal=12, vertical=12
                                        ),
                                        ink=True,
                                        on_click=lambda _: self._open_date_picker(
                                            received_date_state["date"],
                                            on_received_date_picked,
                                            max_date=date.today(),
                                        ),
                                        content=ft.Row(
                                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                            controls=[
                                                received_date_text,
                                                ft.Icon(
                                                    ft.Icons.CALENDAR_MONTH,
                                                    size=18,
                                                    color=p.expense_accent,
                                                ),
                                            ],
                                        ),
                                    ),
                                    ft.IconButton(
                                        icon=ft.Icons.CLEAR,
                                        icon_color=p.text_muted,
                                        tooltip="Clear date",
                                        on_click=clear_received_date,
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Column(
                        spacing=6,
                        controls=[
                            ft.Text(
                                "Emergency Fund Monthly Cut",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=p.text_muted,
                            ),
                            ft.Row([fixed_chip, pct_chip], spacing=8),
                            split_val_tf,
                        ],
                    ),
                    goal_tf,
                    auto_credit_cb,
                    ft.Button(
                        "Save Allowance Rules",
                        icon=ft.Icons.CHECK_CIRCLE,
                        bgcolor=p.expense_accent,
                        color=p.expense_btn_fg,
                        width=480,
                        on_click=save_rules,
                    ),
                ],
            )
        )

        # Standalone PDF Export Card
        async def export_pdf_clicked(_: ft.ControlEvent) -> None:
            try:
                pdf_bytes = build_pdf_report_bytes(self.state)
                default_name = f"pocketguard-report-{format_date_iso(date.today())}.pdf"
                saved_path = await self.file_picker.save_file(
                    dialog_title="Save PocketGuard PDF Report",
                    file_name=default_name,
                    file_type=ft.FilePickerFileType.CUSTOM,
                    allowed_extensions=["pdf"],
                    src_bytes=pdf_bytes,
                )
                if not saved_path:
                    return
                if not saved_path.startswith("content://"):
                    target = Path(saved_path)
                    if not target.exists() or target.stat().st_size == 0:
                        target.write_bytes(pdf_bytes)
                self._toast(f"PDF Report saved: {Path(saved_path).name}")
            except Exception as exc:
                self._toast(f"Could not export PDF: {exc}", is_error=True)

        pdf_card = self._card(
            ft.Column(
                spacing=10,
                controls=[
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.PICTURE_AS_PDF, size=20, color=p.expense_accent),
                            ft.Text(
                                "PDF Report",
                                size=15,
                                weight=ft.FontWeight.BOLD,
                                color=p.text_primary,
                            ),
                        ],
                    ),
                    ft.Text(
                        "Save a clean offline PDF report containing your allowance details, "
                        "date received, emergency fund progress, and expense table.",
                        size=13,
                        color=p.text_muted,
                    ),
                    ft.Button(
                        "Export PDF Report",
                        icon=ft.Icons.PICTURE_AS_PDF,
                        bgcolor=p.emergency_accent,
                        color=p.emergency_btn_fg,
                        width=480,
                        on_click=export_pdf_clicked,
                    ),
                ],
            )
        )

        # Clear All Data Card with explicit confirmation dialog
        reset_card = self._card(
            ft.Column(
                spacing=8,
                controls=[
                    ft.Text(
                        "Data Management",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    ft.Text(
                        "Erase all locally stored accounts, transactions, and rules from this device.",
                        size=12,
                        color=p.text_muted,
                    ),
                    ft.Button(
                        "Clear All Data",
                        icon=ft.Icons.WARNING_AMBER,
                        bgcolor=p.danger_bg,
                        color=p.danger_text,
                        width=480,
                        on_click=lambda _: self._open_clear_data_confirmation(),
                    ),
                ],
            )
        )

        return [theme_card, rules_card, pdf_card, reset_card]

    def _open_clear_data_confirmation(self) -> None:
        p = self.p

        def do_clear(_: ft.ControlEvent) -> None:
            self.page.pop_dialog()
            preserved_theme = self.state.settings.theme_mode
            fresh = create_initial_state(date.today())
            fresh.settings.theme_mode = preserved_theme
            self._persist(fresh)
            self._toast("All data cleared.")
            self.render()
            self._open_onboarding_dialog()

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=p.bg_card,
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.WARNING_AMBER, color=p.danger_accent),
                    ft.Text("Clear All Data?", color=p.text_primary),
                ],
            ),
            content=ft.Text(
                f"Are you sure you want to clear all data? This will permanently delete all "
                f"{len(self.state.transactions)} transaction(s), allowance history, and student settings.",
                color=p.text_muted,
                size=13,
            ),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: self.page.pop_dialog()),
                ft.Button(
                    "Yes, Clear All Data",
                    bgcolor=p.danger_accent,
                    color="#FFFFFF",
                    on_click=do_clear,
                ),
            ],
        )
        self.page.show_dialog(dlg)

    # ------------------------------------------------------------------
    # Actions & Dialogs
    # ------------------------------------------------------------------
    def _deposit_month(self, month_key: str) -> None:
        if month_key in self.state.credited_months:
            self._toast(f"{format_month_label(month_key)} allowance is already credited.")
            return
        next_state, credited, split = credit_monthly_allowance(
            self.state, month_key, date.today()
        )
        if credited:
            self._persist(next_state)
            sym = self.state.settings.currency_symbol
            self._toast(
                f"{format_month_label(month_key)} split: "
                f"{format_money(split.to_expense, sym)} Expense + "
                f"{format_money(split.to_emergency, sym)} Emergency"
            )
            self.render()

    def _open_onboarding_dialog(self) -> None:
        p = self.p
        s = self.state.settings
        today = date.today()
        current_month = format_month_key(today)

        name_tf = ft.TextField(
            label="Your Name",
            hint_text="e.g. Aarav",
            value="" if s.student_name == "Student" else s.student_name,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
        )
        currency_dd = ft.Dropdown(
            label="Currency",
            value=s.currency_code,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
            options=[ft.dropdown.Option(key=c[0], text=c[2]) for c in CURRENCY_PRESETS],
        )
        allowance_tf = ft.TextField(
            label="Monthly Allowance",
            value=f"{s.monthly_allowance:g}",
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
        )
        day_tf = ft.TextField(
            label="Allowance Day (1–31)",
            value=str(s.allowance_day),
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
        )
        split_mode_state = {"mode": s.emergency_split_mode}
        split_tf = ft.TextField(
            label="Emergency Auto-Save Amount",
            value=f"{s.emergency_split_value:g}",
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
        )
        start_exp_tf = ft.TextField(
            label="Start Expense",
            value="0",
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
        )
        start_emg_tf = ft.TextField(
            label="Start Emergency",
            value="0",
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
        )
        goal_tf = ft.TextField(
            label="Goal",
            value=f"{s.emergency_goal:g}",
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
        )
        credit_now_cb = ft.Checkbox(
            label="Deposit this month's allowance split right now",
            value=True,
            active_color=p.emergency_accent,
        )

        preview_exp = ft.Text(size=15, weight=ft.FontWeight.BOLD, color=p.expense_text)
        preview_emg = ft.Text(size=15, weight=ft.FontWeight.BOLD, color=p.emergency_text)

        def refresh_preview(_: ft.ControlEvent | None = None) -> None:
            code = currency_dd.value or "INR"
            sym = next((c[1] for c in CURRENCY_PRESETS if c[0] == code), "₹")
            tmp = StudentSettings(
                monthly_allowance=_parse_float(allowance_tf.value or "0"),
                emergency_split_mode=split_mode_state["mode"],
                emergency_split_value=_parse_float(split_tf.value or "0"),
            )
            sp = compute_allowance_split(tmp)
            preview_exp.value = f"{format_money(sp.to_expense, sym)}/mo"
            preview_emg.value = f"{format_money(sp.to_emergency, sym)}/mo"
            self.page.update()

        fixed_btn = ft.Container(
            expand=True,
            padding=10,
            border_radius=12,
            alignment=ft.Alignment.CENTER,
            bgcolor=p.expense_pill_bg,
            border=ft.Border.all(1, p.expense_accent),
            ink=True,
            content=ft.Text("Fixed", size=12, weight=ft.FontWeight.W_600, color=p.text_primary),
        )
        pct_btn = ft.Container(
            expand=True,
            padding=10,
            border_radius=12,
            alignment=ft.Alignment.CENTER,
            bgcolor=p.bg_elevated,
            border=ft.Border.all(1, p.border),
            ink=True,
            content=ft.Text(
                "Percent (%)", size=12, weight=ft.FontWeight.W_600, color=p.text_primary
            ),
        )

        def set_mode(m: str) -> None:
            split_mode_state["mode"] = m
            fixed_btn.bgcolor = p.expense_pill_bg if m == "fixed" else p.bg_elevated
            fixed_btn.border = ft.Border.all(1, p.expense_accent if m == "fixed" else p.border)
            pct_btn.bgcolor = p.expense_pill_bg if m == "percent" else p.bg_elevated
            pct_btn.border = ft.Border.all(1, p.expense_accent if m == "percent" else p.border)
            split_tf.label = (
                "Emergency Auto-Save (%)" if m == "percent" else "Emergency Auto-Save Amount"
            )
            refresh_preview()

        fixed_btn.on_click = lambda _: set_mode("fixed")
        pct_btn.on_click = lambda _: set_mode("percent")
        allowance_tf.on_change = refresh_preview
        split_tf.on_change = refresh_preview
        currency_dd.on_select = refresh_preview

        init_sp = compute_allowance_split(s)
        preview_exp.value = f"{format_money(init_sp.to_expense, s.currency_symbol)}/mo"
        preview_emg.value = f"{format_money(init_sp.to_emergency, s.currency_symbol)}/mo"

        def submit_onboarding(_: ft.ControlEvent) -> None:
            code = currency_dd.value or "INR"
            found = next((c for c in CURRENCY_PRESETS if c[0] == code), CURRENCY_PRESETS[0])
            credit_now = bool(credit_now_cb.value)
            parsed_day = clamp_allowance_day(_parse_int(day_tf.value or "1", 1))
            new_settings = StudentSettings(
                student_name=(name_tf.value or "").strip() or "Student",
                currency_code=found[0],
                currency_symbol=found[1],
                monthly_allowance=_parse_float(allowance_tf.value or "0"),
                emergency_split_mode=split_mode_state["mode"],
                emergency_split_value=_parse_float(split_tf.value or "0"),
                allowance_day=parsed_day,
                last_allowance_received_date="",
                auto_credit_allowance=True,
                allowance_start_month=(
                    current_month if credit_now else next_month_key(current_month)
                ),
                emergency_goal=_parse_float(goal_tf.value or "0"),
                onboarding_complete=True,
                theme_mode=self.state.settings.theme_mode,
            )

            next_state = TrackerState(settings=new_settings, transactions=[], credited_months=[])
            today_iso = format_date_iso(today)
            open_exp = _parse_float(start_exp_tf.value or "0")
            open_emg = _parse_float(start_emg_tf.value or "0")

            if open_exp > 0:
                next_state = add_account_credit(
                    next_state,
                    account="expense",
                    amount=open_exp,
                    category="Opening Balance",
                    note="Starting Expense Account balance",
                    tx_date=today_iso,
                    kind="opening_balance",
                )
            if open_emg > 0:
                next_state = add_account_credit(
                    next_state,
                    account="emergency",
                    amount=open_emg,
                    category="Opening Balance",
                    note="Starting Emergency Fund balance",
                    tx_date=today_iso,
                    kind="opening_balance",
                )
            if credit_now and new_settings.monthly_allowance > 0:
                next_state, _, _ = credit_monthly_allowance(next_state, current_month, today)

            self.page.pop_dialog()
            self._persist(next_state)
            self._toast("Accounts ready! Welcome to PocketGuard.")
            self.render()

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=p.bg_card,
            title=ft.Column(
                spacing=2,
                controls=[
                    ft.Text(
                        "Welcome to PocketGuard",
                        size=18,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    ft.Text("Set up your 2 offline student accounts", size=12, color=p.text_muted),
                ],
            ),
            content=ft.Container(
                width=420,
                content=ft.Column(
                    spacing=10,
                    scroll=ft.ScrollMode.AUTO,
                    tight=True,
                    controls=[
                        ft.Row(
                            spacing=8,
                            controls=[
                                ft.Container(
                                    expand=True,
                                    bgcolor=p.expense_pill_bg,
                                    border=ft.Border.all(1, p.expense_hero_border),
                                    border_radius=12,
                                    padding=10,
                                    content=ft.Column(
                                        spacing=2,
                                        controls=[
                                            ft.Text(
                                                "Account 1 • Expense",
                                                size=11,
                                                color=p.expense_text,
                                            ),
                                            preview_exp,
                                        ],
                                    ),
                                ),
                                ft.Container(
                                    expand=True,
                                    bgcolor=p.emergency_pill_bg,
                                    border=ft.Border.all(1, p.emergency_hero_border),
                                    border_radius=12,
                                    padding=10,
                                    content=ft.Column(
                                        spacing=2,
                                        controls=[
                                            ft.Text(
                                                "Account 2 • Emergency",
                                                size=11,
                                                color=p.emergency_text,
                                            ),
                                            preview_emg,
                                        ],
                                    ),
                                ),
                            ],
                        ),
                        ft.Row([name_tf, currency_dd], spacing=8),
                        ft.Row([allowance_tf, day_tf], spacing=8),
                        ft.Row([fixed_btn, pct_btn], spacing=8),
                        split_tf,
                        ft.Row([start_exp_tf, start_emg_tf, goal_tf], spacing=6),
                        credit_now_cb,
                    ],
                ),
            ),
            actions=[
                ft.Button(
                    "Start Tracking",
                    bgcolor=p.expense_accent,
                    color=p.expense_btn_fg,
                    width=420,
                    on_click=submit_onboarding,
                )
            ],
        )
        self.page.show_dialog(dlg)

    def _open_transaction_dialog(self, initial_mode: str = "expense") -> None:
        p = self.p
        sym = self.state.settings.currency_symbol
        state_box = {
            "mode": initial_mode,
            "category": EXPENSE_CATEGORIES[0][0],
            "date": format_date_iso(date.today()),
            "transfer_from": "expense",
        }

        title_text = ft.Text(size=17, weight=ft.FontWeight.BOLD, color=p.text_primary)
        amount_tf = ft.TextField(
            label=f"Amount ({sym})",
            hint_text="0",
            autofocus=True,
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            text_size=18,
            expand=True,
        )
        date_display = ft.Text(format_display_date(state_box["date"]), size=13, color=p.text_primary)
        note_tf = ft.TextField(
            label="Note (optional)",
            hint_text="e.g. Canteen lunch, bus pass",
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
        )
        move_to_exp_cb = ft.Checkbox(
            label="Move withdrawn money into Expense Account",
            value=False,
            active_color=p.emergency_accent,
        )

        cat_chips: list[ft.Container] = []

        def select_cat(cat_name: str) -> None:
            state_box["category"] = cat_name
            for chip_ctrl, cname in zip(cat_chips, [c[0] for c in EXPENSE_CATEGORIES]):
                selected = cname == cat_name
                chip_ctrl.bgcolor = p.expense_pill_bg if selected else p.bg_elevated
                chip_ctrl.border = ft.Border.all(
                    1, p.expense_accent if selected else p.border
                )
            self.page.update()

        for cname, _, emoji in EXPENSE_CATEGORIES:
            selected = cname == state_box["category"]
            cat_chips.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                    border_radius=10,
                    bgcolor=p.expense_pill_bg if selected else p.bg_elevated,
                    border=ft.Border.all(1, p.expense_accent if selected else p.border),
                    ink=True,
                    on_click=lambda _, c=cname: select_cat(c),
                    content=ft.Text(f"{emoji} {cname}", size=12, color=p.text_primary),
                )
            )

        category_section = ft.Column(
            spacing=6,
            controls=[
                ft.Text("Category", size=12, weight=ft.FontWeight.W_600, color=p.text_muted),
                ft.Row(cat_chips, spacing=6, wrap=True),
            ],
        )

        trf_exp_btn = ft.Container(
            expand=True,
            padding=10,
            border_radius=12,
            alignment=ft.Alignment.CENTER,
            bgcolor=p.expense_pill_bg,
            border=ft.Border.all(1, p.expense_accent),
            ink=True,
            content=ft.Text("Expense → Emergency", size=12, color=p.text_primary),
        )
        trf_emg_btn = ft.Container(
            expand=True,
            padding=10,
            border_radius=12,
            alignment=ft.Alignment.CENTER,
            bgcolor=p.bg_elevated,
            border=ft.Border.all(1, p.border),
            ink=True,
            content=ft.Text("Emergency → Expense", size=12, color=p.text_primary),
        )

        def set_transfer_dir(src: str) -> None:
            state_box["transfer_from"] = src
            trf_exp_btn.bgcolor = p.expense_pill_bg if src == "expense" else p.bg_elevated
            trf_exp_btn.border = ft.Border.all(
                1, p.expense_accent if src == "expense" else p.border
            )
            trf_emg_btn.bgcolor = p.expense_pill_bg if src == "emergency" else p.bg_elevated
            trf_emg_btn.border = ft.Border.all(
                1, p.expense_accent if src == "emergency" else p.border
            )
            self.page.update()

        trf_exp_btn.on_click = lambda _: set_transfer_dir("expense")
        trf_emg_btn.on_click = lambda _: set_transfer_dir("emergency")

        transfer_section = ft.Column(
            spacing=6,
            controls=[
                ft.Text("Direction", size=12, weight=ft.FontWeight.W_600, color=p.text_muted),
                ft.Row([trf_exp_btn, trf_emg_btn], spacing=8),
            ],
        )

        withdraw_section = ft.Container(
            bgcolor=p.danger_bg,
            border=ft.Border.all(1, p.danger_border),
            border_radius=12,
            padding=10,
            content=ft.Column(
                spacing=6,
                controls=[
                    ft.Text(
                        "Emergency Fund is meant for genuine emergencies (medical, urgent travel, repairs).",
                        size=12,
                        color=p.danger_text,
                    ),
                    move_to_exp_cb,
                ],
            ),
        )

        submit_btn = ft.Button(
            "Save Expense",
            bgcolor=p.expense_accent,
            color=p.expense_btn_fg,
            width=420,
        )

        mode_defs = [
            ("expense", "Expense"),
            ("income", "+ Income"),
            ("emergency_topup", "+ Emergency"),
            ("emergency_withdraw", "Use Emergency"),
            ("transfer", "Transfer"),
        ]
        mode_chips: list[ft.Container] = []

        def apply_mode_ui(update_page: bool = True) -> None:
            m = state_box["mode"]
            titles = {
                "expense": "Log Student Expense (Account 1)",
                "income": "Add Money to Expense Account",
                "emergency_topup": "Top Up Emergency Fund (Account 2)",
                "emergency_withdraw": "Withdraw from Emergency Fund",
                "transfer": "Transfer Between Accounts",
            }
            btn_labels = {
                "expense": ("Save Expense", p.expense_accent, p.expense_btn_fg),
                "income": ("Add to Expense Account", p.expense_accent, p.expense_btn_fg),
                "emergency_topup": ("Add to Emergency Fund", p.emergency_accent, p.emergency_btn_fg),
                "emergency_withdraw": ("Confirm Emergency Withdrawal", p.danger_accent, "#FFFFFF"),
                "transfer": ("Complete Transfer", p.expense_accent, p.expense_btn_fg),
            }
            title_text.value = titles[m]
            category_section.visible = m == "expense"
            transfer_section.visible = m == "transfer"
            withdraw_section.visible = m == "emergency_withdraw"
            note_tf.label = (
                "Reason for emergency withdrawal"
                if m == "emergency_withdraw"
                else "Note (optional)"
            )
            lbl, bg, fg = btn_labels[m]
            submit_btn.content = lbl
            submit_btn.bgcolor = bg
            submit_btn.color = fg
            for chip, (mid, _) in zip(mode_chips, mode_defs):
                sel = mid == m
                chip.bgcolor = p.expense_pill_bg if sel else p.bg_elevated
                chip.border = ft.Border.all(1, p.expense_accent if sel else p.border)
            if update_page:
                self.page.update()

        for mid, mlabel in mode_defs:
            mode_chips.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=10, vertical=7),
                    border_radius=10,
                    ink=True,
                    on_click=lambda _, target=mid: (
                        state_box.__setitem__("mode", target),
                        apply_mode_ui(True),
                    ),
                    content=ft.Text(
                        mlabel, size=12, weight=ft.FontWeight.W_600, color=p.text_primary
                    ),
                )
            )
        apply_mode_ui(update_page=False)

        def on_date_picked(iso: str) -> None:
            state_box["date"] = iso
            date_display.value = format_display_date(iso)
            self.page.update()

        def handle_submit(_: ft.ControlEvent) -> None:
            amt = _parse_float(amount_tf.value or "0")
            if amt <= 0:
                amount_tf.error = "Enter an amount > 0"
                self.page.update()
                return

            m = state_box["mode"]
            tx_date = state_box["date"]
            note = note_tf.value or ""

            if m == "expense":
                next_state = add_expense_transaction(
                    self.state,
                    amount=amt,
                    category=state_box["category"],
                    note=note,
                    tx_date=tx_date,
                )
                msg = f"Logged {format_money(amt, sym)} expense"
            elif m == "income":
                next_state = add_account_credit(
                    self.state,
                    account="expense",
                    amount=amt,
                    category="Extra Income",
                    note=note or "Pocket money / side income",
                    tx_date=tx_date,
                )
                msg = f"Added {format_money(amt, sym)} to Expense Account"
            elif m == "emergency_topup":
                next_state = add_account_credit(
                    self.state,
                    account="emergency",
                    amount=amt,
                    category="Emergency Top-Up",
                    note=note or "Manual emergency deposit",
                    tx_date=tx_date,
                )
                msg = f"Added {format_money(amt, sym)} to Emergency Fund"
            elif m == "emergency_withdraw":
                if not note.strip():
                    note_tf.error = "Please enter a reason"
                    self.page.update()
                    return
                next_state = withdraw_from_emergency(
                    self.state,
                    amount=amt,
                    reason=note,
                    tx_date=tx_date,
                    move_to_expense_account=bool(move_to_exp_cb.value),
                )
                msg = f"Withdrew {format_money(amt, sym)} from Emergency Fund"
            else:
                src = state_box["transfer_from"]
                dst = "emergency" if src == "expense" else "expense"
                next_state = transfer_between_accounts(
                    self.state,
                    from_account=src,
                    to_account=dst,
                    amount=amt,
                    note=note,
                    tx_date=tx_date,
                )
                msg = f"Transferred {format_money(amt, sym)}"

            self.page.pop_dialog()
            self._persist(next_state)
            self._toast(msg)
            self.render()

        submit_btn.on_click = handle_submit

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=p.bg_card,
            title=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Container(expand=True, content=title_text),
                    ft.IconButton(
                        icon=ft.Icons.CLOSE,
                        icon_color=p.text_muted,
                        on_click=lambda _: self.page.pop_dialog(),
                    ),
                ],
            ),
            content=ft.Container(
                width=420,
                content=ft.Column(
                    spacing=10,
                    scroll=ft.ScrollMode.AUTO,
                    tight=True,
                    controls=[
                        ft.Row(mode_chips, spacing=6, scroll=ft.ScrollMode.AUTO),
                        ft.Row(
                            spacing=8,
                            controls=[
                                amount_tf,
                                ft.Container(
                                    bgcolor=p.bg_elevated,
                                    border=ft.Border.all(1, p.border),
                                    border_radius=12,
                                    padding=ft.Padding.symmetric(horizontal=10, vertical=12),
                                    ink=True,
                                    on_click=lambda _: self._open_date_picker(
                                        state_box["date"], on_date_picked
                                    ),
                                    content=ft.Row(
                                        spacing=6,
                                        controls=[
                                            ft.Icon(
                                                ft.Icons.CALENDAR_MONTH,
                                                size=16,
                                                color=p.expense_accent,
                                            ),
                                            date_display,
                                        ],
                                    ),
                                ),
                            ],
                        ),
                        category_section,
                        transfer_section,
                        withdraw_section,
                        note_tf,
                    ],
                ),
            ),
            actions=[submit_btn],
        )
        self.page.show_dialog(dlg)

    def _open_edit_transaction_dialog(self, tx: LedgerTransaction) -> None:
        p = self.p
        sym = self.state.settings.currency_symbol
        state_box = {
            "category": tx.category,
            "date": tx.date,
        }

        amount_tf = ft.TextField(
            label=f"Amount ({sym})",
            value=f"{tx.amount:g}",
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
            expand=True,
        )
        date_display = ft.Text(format_display_date(tx.date), size=13, color=p.text_primary)
        note_tf = ft.TextField(
            label="Note",
            value=tx.note,
            bgcolor=p.bg_elevated,
            border_color=p.border,
            border_radius=12,
        )

        is_expense = tx.kind == "expense"
        cat_chips: list[ft.Container] = []

        def select_cat(cat_name: str) -> None:
            state_box["category"] = cat_name
            for chip_ctrl, cname in zip(cat_chips, [c[0] for c in EXPENSE_CATEGORIES]):
                sel = cname == cat_name
                chip_ctrl.bgcolor = p.expense_pill_bg if sel else p.bg_elevated
                chip_ctrl.border = ft.Border.all(1, p.expense_accent if sel else p.border)
            self.page.update()

        if is_expense:
            for cname, _, emoji in EXPENSE_CATEGORIES:
                sel = cname == state_box["category"]
                cat_chips.append(
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        border_radius=10,
                        bgcolor=p.expense_pill_bg if sel else p.bg_elevated,
                        border=ft.Border.all(1, p.expense_accent if sel else p.border),
                        ink=True,
                        on_click=lambda _, c=cname: select_cat(c),
                        content=ft.Text(f"{emoji} {cname}", size=12, color=p.text_primary),
                    )
                )

        def on_date_picked(iso: str) -> None:
            state_box["date"] = iso
            date_display.value = format_display_date(iso)
            self.page.update()

        def save_edit(_: ft.ControlEvent) -> None:
            amt = _parse_float(amount_tf.value or "0")
            if amt <= 0:
                amount_tf.error = "Enter an amount > 0"
                self.page.update()
                return
            next_state = update_transaction(
                self.state,
                tx.id,
                amount=amt,
                category=state_box["category"],
                note=note_tf.value or "",
                tx_date=state_box["date"],
            )
            self.page.pop_dialog()
            self._persist(next_state)
            self._toast("Transaction updated.")
            self.render()

        content_controls: list[ft.Control] = [
            ft.Row(
                spacing=8,
                controls=[
                    amount_tf,
                    ft.Container(
                        bgcolor=p.bg_elevated,
                        border=ft.Border.all(1, p.border),
                        border_radius=12,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=12),
                        ink=True,
                        on_click=lambda _: self._open_date_picker(
                            state_box["date"], on_date_picked
                        ),
                        content=ft.Row(
                            spacing=6,
                            controls=[
                                ft.Icon(ft.Icons.CALENDAR_MONTH, size=16, color=p.expense_accent),
                                date_display,
                            ],
                        ),
                    ),
                ],
            )
        ]
        if is_expense:
            content_controls.append(
                ft.Column(
                    spacing=6,
                    controls=[
                        ft.Text("Category", size=12, weight=ft.FontWeight.W_600, color=p.text_muted),
                        ft.Row(cat_chips, spacing=6, wrap=True),
                    ],
                )
            )
        content_controls.append(note_tf)

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=p.bg_card,
            title=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text(
                        "Edit Expense" if is_expense else "Edit Transaction",
                        size=17,
                        weight=ft.FontWeight.BOLD,
                        color=p.text_primary,
                    ),
                    ft.IconButton(
                        icon=ft.Icons.CLOSE,
                        icon_color=p.text_muted,
                        on_click=lambda _: self.page.pop_dialog(),
                    ),
                ],
            ),
            content=ft.Container(
                width=420,
                content=ft.Column(
                    content_controls,
                    spacing=10,
                    scroll=ft.ScrollMode.AUTO,
                    tight=True,
                ),
            ),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: self.page.pop_dialog()),
                ft.Button(
                    "Save Changes",
                    bgcolor=p.expense_accent,
                    color=p.expense_btn_fg,
                    on_click=save_edit,
                ),
            ],
        )
        self.page.show_dialog(dlg)


async def launch_app(page: ft.Page) -> None:
    custom_dir = os.getenv("FLET_APP_STORAGE_DATA")
    if not custom_dir and not page.web:
        try:
            custom_dir = await ft.StoragePaths().get_application_support_directory()
        except Exception:
            custom_dir = None
    data_dir = resolve_data_dir(custom_dir)
    db = PocketGuardDB(Path(data_dir) / "pocketguard.db")
    PocketGuardApp(page, db)
