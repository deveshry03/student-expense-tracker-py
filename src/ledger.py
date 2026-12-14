from __future__ import annotations

import calendar
from dataclasses import dataclass, field, replace
from datetime import date, datetime
import uuid

EXPENSE_CATEGORIES: list[tuple[str, str, str]] = [
    ("Food & Canteen", "#F97316", "🍜"),
    ("Hostel & Rent", "#8B5CF6", "🏠"),
    ("Travel & Metro", "#06B6D4", "🚇"),
    ("Books & Study", "#3B82F6", "📚"),
    ("Recharge & WiFi", "#10B981", "📱"),
    ("Hangouts & Fun", "#EC4899", "🎬"),
    ("Health & Care", "#EF4444", "🩺"),
    ("Misc", "#64748B", "🧾"),
]

CATEGORY_META: dict[str, tuple[str, str]] = {
    name: (color, emoji) for name, color, emoji in EXPENSE_CATEGORIES
}

CURRENCY_PRESETS: list[tuple[str, str, str]] = [
    ("INR", "₹", "Indian Rupee (₹)"),
    ("USD", "$", "US Dollar ($)"),
    ("EUR", "€", "Euro (€)"),
    ("GBP", "£", "British Pound (£)"),
]


@dataclass
class StudentSettings:
    student_name: str = "Student"
    currency_symbol: str = "₹"
    currency_code: str = "INR"
    monthly_allowance: float = 10000.0
    emergency_split_mode: str = "fixed"  # "fixed" | "percent"
    emergency_split_value: float = 2000.0
    allowance_day: int = 1  # 1..31 (clamped to last day of shorter months)
    last_allowance_received_date: str = ""  # YYYY-MM-DD or ""
    auto_credit_allowance: bool = True
    allowance_start_month: str = ""  # YYYY-MM
    emergency_goal: float = 25000.0
    onboarding_complete: bool = False
    theme_mode: str = "dark"  # "dark" | "light"


@dataclass
class LedgerTransaction:
    id: str
    account: str  # "expense" | "emergency"
    direction: str  # "credit" | "debit"
    kind: str
    amount: float
    category: str
    note: str
    date: str  # YYYY-MM-DD
    cycle_month: str | None = None
    group_id: str | None = None
    created_at: str = ""


@dataclass
class TrackerState:
    settings: StudentSettings
    transactions: list[LedgerTransaction] = field(default_factory=list)
    credited_months: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AllowanceSplit:
    total_allowance: float
    to_emergency: float
    to_expense: float


@dataclass(frozen=True)
class CategoryBreakdownItem:
    category: str
    amount: float
    percent: int
    color: str
    emoji: str


@dataclass(frozen=True)
class PaydayCycleInfo:
    next_payday: date
    days_remaining: int
    raw_days_remaining: int
    is_overdue: bool
    used_received_date: bool


def round_money(value: float) -> float:
    return round(float(value) + 1e-9, 2)


def make_id(prefix: str = "tx") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def format_month_key(d: date | datetime) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def format_date_iso(d: date | datetime) -> str:
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}"


def next_month_key(month_key: str) -> str:
    y_str, m_str = month_key.split("-")
    y, m = int(y_str), int(m_str) + 1
    if m > 12:
        m = 1
        y += 1
    return f"{y:04d}-{m:02d}"


def format_month_label(month_key: str) -> str:
    y_str, m_str = month_key.split("-")
    d = date(int(y_str), int(m_str), 1)
    return d.strftime("%b %Y")


def format_display_date(date_iso: str) -> str:
    if not date_iso:
        return "Not recorded"
    try:
        parsed = date.fromisoformat(date_iso)
        return parsed.strftime("%d %b %Y")
    except ValueError:
        return date_iso


def clamp_allowance_day(day: int) -> int:
    return min(31, max(1, int(day)))


def effective_allowance_day(year: int, month: int, allowance_day: int) -> int:
    """Return the payday for a given year/month, falling back to month's last day."""
    clamped = clamp_allowance_day(allowance_day)
    last_day = calendar.monthrange(year, month)[1]
    return min(clamped, last_day)


def _format_indian_grouped(integer_part: int) -> str:
    s = str(integer_part)
    if len(s) <= 3:
        return s
    last_three = s[-3:]
    rest = s[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return ",".join(groups) + "," + last_three


def format_money(amount: float, symbol: str = "₹") -> str:
    rounded = round_money(amount)
    negative = rounded < 0
    abs_val = abs(rounded)
    whole = int(abs_val)
    frac = round((abs_val - whole) * 100)
    if frac == 100:
        whole += 1
        frac = 0

    if symbol == "₹":
        num_str = _format_indian_grouped(whole)
    else:
        num_str = f"{whole:,}"

    if frac > 0:
        num_str = f"{num_str}.{frac:02d}"

    return f"-{symbol}{num_str}" if negative else f"{symbol}{num_str}"


def create_default_settings(today: date | datetime | None = None) -> StudentSettings:
    ref = today.date() if isinstance(today, datetime) else (today or date.today())
    return StudentSettings(
        student_name="Student",
        currency_symbol="₹",
        currency_code="INR",
        monthly_allowance=10000.0,
        emergency_split_mode="fixed",
        emergency_split_value=2000.0,
        allowance_day=1,
        last_allowance_received_date="",
        auto_credit_allowance=True,
        allowance_start_month=format_month_key(ref),
        emergency_goal=25000.0,
        onboarding_complete=False,
        theme_mode="dark",
    )


def create_initial_state(today: date | datetime | None = None) -> TrackerState:
    return TrackerState(
        settings=create_default_settings(today),
        transactions=[],
        credited_months=[],
    )


def compute_allowance_split(settings: StudentSettings) -> AllowanceSplit:
    total = max(0.0, round_money(settings.monthly_allowance))
    if total == 0:
        return AllowanceSplit(total_allowance=0.0, to_emergency=0.0, to_expense=0.0)

    if settings.emergency_split_mode == "percent":
        pct = min(100.0, max(0.0, float(settings.emergency_split_value)))
        to_emergency = round_money((total * pct) / 100.0)
    else:
        to_emergency = round_money(min(total, max(0.0, float(settings.emergency_split_value))))

    to_expense = round_money(max(0.0, total - to_emergency))
    return AllowanceSplit(
        total_allowance=total,
        to_emergency=to_emergency,
        to_expense=to_expense,
    )


def get_account_balance(transactions: list[LedgerTransaction], account: str) -> float:
    balance = 0.0
    for tx in transactions:
        if tx.account != account:
            continue
        balance += tx.amount if tx.direction == "credit" else -tx.amount
    return round_money(balance)


def get_monthly_expenses_total(
    transactions: list[LedgerTransaction], month_key: str
) -> float:
    total = sum(
        tx.amount
        for tx in transactions
        if tx.account == "expense"
        and tx.kind == "expense"
        and tx.direction == "debit"
        and tx.date.startswith(month_key)
    )
    return round_money(total)


def get_category_breakdown(
    transactions: list[LedgerTransaction], month_key: str
) -> list[CategoryBreakdownItem]:
    totals: dict[str, float] = {}
    grand_total = 0.0
    for tx in transactions:
        if (
            tx.account == "expense"
            and tx.kind == "expense"
            and tx.direction == "debit"
            and tx.date.startswith(month_key)
        ):
            totals[tx.category] = totals.get(tx.category, 0.0) + tx.amount
            grand_total += tx.amount

    items: list[CategoryBreakdownItem] = []
    for category, amount in totals.items():
        color, emoji = CATEGORY_META.get(category, ("#64748B", "🧾"))
        pct = round((amount / grand_total) * 100) if grand_total > 0 else 0
        items.append(
            CategoryBreakdownItem(
                category=category,
                amount=round_money(amount),
                percent=pct,
                color=color,
                emoji=emoji,
            )
        )
    items.sort(key=lambda item: item.amount, reverse=True)
    return items


def add_one_month_clamped(base_date: date) -> date:
    """Return the date 1 month after base_date, clamping day 29-31 to shorter months."""
    if base_date.month == 12:
        next_year, next_month = base_date.year + 1, 1
    else:
        next_year, next_month = base_date.year, base_date.month + 1
    clamped_day = effective_allowance_day(next_year, next_month, base_date.day)
    return date(next_year, next_month, clamped_day)


def get_next_allowance_date(
    allowance_day: int, today: date | datetime | None = None
) -> date:
    """Return the next upcoming allowance date based on allowance_day (1-31)."""
    ref = today.date() if isinstance(today, datetime) else (today or date.today())
    this_month_payday = effective_allowance_day(ref.year, ref.month, allowance_day)
    if ref.day < this_month_payday:
        return date(ref.year, ref.month, this_month_payday)

    if ref.month == 12:
        next_year, next_month = ref.year + 1, 1
    else:
        next_year, next_month = ref.year, ref.month + 1
    next_payday = effective_allowance_day(next_year, next_month, allowance_day)
    return date(next_year, next_month, next_payday)


def get_payday_cycle_info(
    allowance_day: int,
    last_allowance_received_date: str = "",
    today: date | datetime | None = None,
) -> PaydayCycleInfo:
    """Compute next payday, days remaining (clamped >= 1), and overdue status."""
    ref = today.date() if isinstance(today, datetime) else (today or date.today())
    received_date: date | None = None
    if last_allowance_received_date:
        try:
            received_date = date.fromisoformat(last_allowance_received_date)
        except ValueError:
            received_date = None

    if received_date is not None:
        next_payday = add_one_month_clamped(received_date)
        raw_days = (next_payday - ref).days
        return PaydayCycleInfo(
            next_payday=next_payday,
            days_remaining=max(1, raw_days),
            raw_days_remaining=raw_days,
            is_overdue=raw_days <= 0,
            used_received_date=True,
        )

    next_payday = get_next_allowance_date(allowance_day, ref)
    raw_days = (next_payday - ref).days
    return PaydayCycleInfo(
        next_payday=next_payday,
        days_remaining=max(1, raw_days),
        raw_days_remaining=raw_days,
        is_overdue=raw_days <= 0,
        used_received_date=False,
    )


def get_days_until_next_allowance(
    allowance_day: int,
    today: date | datetime | None = None,
    last_allowance_received_date: str = "",
) -> int:
    """Count days from today until the next payday (clamped to at least 1)."""
    return get_payday_cycle_info(
        allowance_day=allowance_day,
        last_allowance_received_date=last_allowance_received_date,
        today=today,
    ).days_remaining


def get_safe_daily_spend(
    expense_balance: float,
    today: date | datetime | None = None,
    allowance_day: int = 1,
    last_allowance_received_date: str = "",
) -> float:
    if expense_balance <= 0:
        return 0.0
    days_remaining = get_days_until_next_allowance(
        allowance_day,
        today,
        last_allowance_received_date=last_allowance_received_date,
    )
    return round_money(expense_balance / days_remaining)


def get_emergency_streak_months(transactions: list[LedgerTransaction]) -> int:
    months = {
        tx.cycle_month
        for tx in transactions
        if tx.account == "emergency"
        and tx.kind == "allowance_emergency"
        and tx.cycle_month
    }
    return len(months)


def credit_monthly_allowance(
    state: TrackerState,
    cycle_month: str,
    today: date | datetime | None = None,
    override_allowance: float | None = None,
) -> tuple[TrackerState, bool, AllowanceSplit]:
    if cycle_month in state.credited_months:
        return state, False, compute_allowance_split(state.settings)

    settings_for_split = (
        replace(state.settings, monthly_allowance=override_allowance)
        if override_allowance is not None
        else state.settings
    )
    split = compute_allowance_split(settings_for_split)
    if split.total_allowance <= 0:
        return state, False, split

    now = today if isinstance(today, datetime) else datetime.now()
    ref_date = today.date() if isinstance(today, datetime) else (today or date.today())
    date_iso = format_date_iso(ref_date)
    now_iso = now.isoformat(timespec="seconds")
    group_id = make_id("allow")
    label = format_month_label(cycle_month)

    new_entries: list[LedgerTransaction] = []
    if split.to_expense > 0:
        new_entries.append(
            LedgerTransaction(
                id=make_id("tx"),
                account="expense",
                direction="credit",
                kind="allowance_expense",
                amount=split.to_expense,
                category="Monthly Allowance",
                note=f"{label} allowance (after emergency allocation)",
                date=date_iso,
                cycle_month=cycle_month,
                group_id=group_id,
                created_at=now_iso,
            )
        )
    if split.to_emergency > 0:
        new_entries.append(
            LedgerTransaction(
                id=make_id("tx"),
                account="emergency",
                direction="credit",
                kind="allowance_emergency",
                amount=split.to_emergency,
                category="Monthly Auto-Save",
                note=f"{label} emergency fund contribution",
                date=date_iso,
                cycle_month=cycle_month,
                group_id=group_id,
                created_at=now_iso,
            )
        )

    updated_settings = replace(state.settings, last_allowance_received_date=date_iso)
    next_state = TrackerState(
        settings=updated_settings,
        transactions=[*new_entries, *state.transactions],
        credited_months=sorted({*state.credited_months, cycle_month}),
    )
    return next_state, True, split


def apply_auto_monthly_allowance(
    state: TrackerState, today: date | datetime | None = None
) -> tuple[TrackerState, str | None, AllowanceSplit | None]:
    settings = state.settings
    if (
        not settings.onboarding_complete
        or not settings.auto_credit_allowance
        or settings.monthly_allowance <= 0
    ):
        return state, None, None

    ref = today.date() if isinstance(today, datetime) else (today or date.today())
    current_month = format_month_key(ref)
    if settings.allowance_start_month and current_month < settings.allowance_start_month:
        return state, None, None

    payday = effective_allowance_day(ref.year, ref.month, settings.allowance_day)
    if ref.day < payday:
        return state, None, None

    if current_month in state.credited_months:
        return state, None, None

    next_state, credited, split = credit_monthly_allowance(state, current_month, ref)
    if credited:
        return next_state, current_month, split
    return state, None, None


def add_expense_transaction(
    state: TrackerState,
    *,
    amount: float,
    category: str,
    note: str,
    tx_date: str,
) -> TrackerState:
    clean_amount = round_money(amount)
    if clean_amount <= 0:
        return state
    tx = LedgerTransaction(
        id=make_id("tx"),
        account="expense",
        direction="debit",
        kind="expense",
        amount=clean_amount,
        category=category,
        note=note.strip() or category,
        date=tx_date,
        created_at=datetime.now().isoformat(timespec="seconds"),
    )
    return TrackerState(
        settings=state.settings,
        transactions=[tx, *state.transactions],
        credited_months=list(state.credited_months),
    )


def update_transaction(
    state: TrackerState,
    tx_id: str,
    *,
    amount: float,
    category: str,
    note: str,
    tx_date: str,
) -> TrackerState:
    """Update an editable single transaction (expense, income, or top-up)."""
    clean_amount = round_money(amount)
    if clean_amount <= 0:
        return state

    updated: list[LedgerTransaction] = []
    changed = False
    for tx in state.transactions:
        if tx.id == tx_id and tx.group_id is None:
            updated.append(
                replace(
                    tx,
                    amount=clean_amount,
                    category=category or tx.category,
                    note=note.strip() or category or tx.category,
                    date=tx_date,
                )
            )
            changed = True
        else:
            updated.append(tx)

    if not changed:
        return state
    return TrackerState(
        settings=state.settings,
        transactions=updated,
        credited_months=list(state.credited_months),
    )


def add_account_credit(
    state: TrackerState,
    *,
    account: str,
    amount: float,
    category: str,
    note: str,
    tx_date: str,
    kind: str | None = None,
) -> TrackerState:
    clean_amount = round_money(amount)
    if clean_amount <= 0:
        return state
    resolved_kind = kind or ("emergency_topup" if account == "emergency" else "income")
    tx = LedgerTransaction(
        id=make_id("tx"),
        account=account,
        direction="credit",
        kind=resolved_kind,
        amount=clean_amount,
        category=category,
        note=note.strip() or category,
        date=tx_date,
        created_at=datetime.now().isoformat(timespec="seconds"),
    )
    return TrackerState(
        settings=state.settings,
        transactions=[tx, *state.transactions],
        credited_months=list(state.credited_months),
    )


def withdraw_from_emergency(
    state: TrackerState,
    *,
    amount: float,
    reason: str,
    tx_date: str,
    move_to_expense_account: bool = False,
) -> TrackerState:
    clean_amount = round_money(amount)
    if clean_amount <= 0:
        return state

    group_id = make_id("trf") if move_to_expense_account else None
    now_iso = datetime.now().isoformat(timespec="seconds")
    clean_reason = reason.strip() or "Emergency expense"

    debit_emergency = LedgerTransaction(
        id=make_id("tx"),
        account="emergency",
        direction="debit",
        kind="emergency_withdraw",
        amount=clean_amount,
        category="Emergency Withdrawal",
        note=clean_reason,
        date=tx_date,
        group_id=group_id,
        created_at=now_iso,
    )

    additions: list[LedgerTransaction] = [debit_emergency]
    if move_to_expense_account:
        additions.insert(
            0,
            LedgerTransaction(
                id=make_id("tx"),
                account="expense",
                direction="credit",
                kind="transfer_in",
                amount=clean_amount,
                category="From Emergency Fund",
                note=f"Emergency transfer: {clean_reason}",
                date=tx_date,
                group_id=group_id,
                created_at=now_iso,
            ),
        )

    return TrackerState(
        settings=state.settings,
        transactions=[*additions, *state.transactions],
        credited_months=list(state.credited_months),
    )


def transfer_between_accounts(
    state: TrackerState,
    *,
    from_account: str,
    to_account: str,
    amount: float,
    note: str,
    tx_date: str,
) -> TrackerState:
    clean_amount = round_money(amount)
    if clean_amount <= 0 or from_account == to_account:
        return state

    group_id = make_id("trf")
    now_iso = datetime.now().isoformat(timespec="seconds")
    label = note.strip() or (
        "Moved to Emergency Fund"
        if to_account == "emergency"
        else "Moved to Expense Account"
    )

    out_tx = LedgerTransaction(
        id=make_id("tx"),
        account=from_account,
        direction="debit",
        kind="transfer_out",
        amount=clean_amount,
        category="To Emergency Fund" if to_account == "emergency" else "To Expense Account",
        note=label,
        date=tx_date,
        group_id=group_id,
        created_at=now_iso,
    )
    in_tx = LedgerTransaction(
        id=make_id("tx"),
        account=to_account,
        direction="credit",
        kind="transfer_in",
        amount=clean_amount,
        category=(
            "From Expense Account" if from_account == "expense" else "From Emergency Fund"
        ),
        note=label,
        date=tx_date,
        group_id=group_id,
        created_at=now_iso,
    )
    return TrackerState(
        settings=state.settings,
        transactions=[in_tx, out_tx, *state.transactions],
        credited_months=list(state.credited_months),
    )


def delete_transaction(state: TrackerState, tx_id: str) -> TrackerState:
    target = next((tx for tx in state.transactions if tx.id == tx_id), None)
    if target is None:
        return state

    ids_to_remove = {tx_id}
    cycle_month_to_remove: str | None = target.cycle_month

    if target.group_id:
        for tx in state.transactions:
            if tx.group_id == target.group_id:
                ids_to_remove.add(tx.id)
                if tx.cycle_month:
                    cycle_month_to_remove = tx.cycle_month

    remaining_tx = [tx for tx in state.transactions if tx.id not in ids_to_remove]
    remaining_months = (
        [m for m in state.credited_months if m != cycle_month_to_remove]
        if cycle_month_to_remove
        else list(state.credited_months)
    )
    return TrackerState(
        settings=state.settings,
        transactions=remaining_tx,
        credited_months=remaining_months,
    )
