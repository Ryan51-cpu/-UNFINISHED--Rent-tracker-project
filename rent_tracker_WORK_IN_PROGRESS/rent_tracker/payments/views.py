# payments/views.py
from decimal import Decimal
from datetime import date, datetime
import traceback

from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.http import JsonResponse
from django.db import transaction
from django.db.models import Sum, Q
from django.template.loader import render_to_string
from django.utils.timezone import now
from django.contrib.auth import logout
import os, calendar, json
from decimal import Decimal
from django.conf import settings
from django.utils.safestring import mark_safe
from datetime import date, timedelta
import requests
from uuid import UUID

from .models import Client, Building, Payment, Expense
NUMERIC_COLUMNS = ["Advance", "Rent", "Gas", "Water", "Service Charge", "Total"]

# --------------------
# HELPERS
# --------------------

def make_json_safe(x):
    """Convert NaN/NaT/Timestamps to JSON-safe values."""
    if pd.isna(x):
        return None
    elif isinstance(x, (pd.Timestamp, pd.Timedelta)):
        return str(x)  # or x.strftime("%Y-%m-%d") if date only
    return x


def money(value):
    try:
        return Decimal(str(value))
    except:
        return Decimal("0.00")

def read_excel_smart(file):
    df_preview = pd.read_excel(file, header=None)
    header_row_index = 0
    for i in range(min(10, len(df_preview))):
        row_values = df_preview.iloc[i].astype(str).tolist()
        if any("Building" in v or "Rentee" in v for v in row_values):
            header_row_index = i
            break

    file.seek(0)
    df = pd.read_excel(file, header=header_row_index)
    df = df.dropna(axis=1, how='all')
    df.columns = [str(c).replace("Unnamed: ", "").strip() for c in df.columns]

    # Convert numeric columns safely
    for col in NUMERIC_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
            # Convert Decimal to string for session storage
            df[col] = df[col].apply(lambda x: str(Decimal(x)))

    # Convert datetime columns to ISO strings
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            df[col] = df[col].dt.strftime("%Y-%m-%d %H:%M:%S").fillna("")

    # Replace NaNs in strings
    df = df.fillna("")

    return df


@require_POST
def logout_view(request):
    logout(request)
    return redirect('login')

def money(value):
    """Convert safely to Decimal."""
    return Decimal(str(value or 0))


def total_due_component(client):
    """Total monthly rent including utilities."""
    return money(client.monthly_rent) + money(client.water) + money(client.gas) + money(client.service_charge)


def get_clients_queryset(status_filter=None, query=None):
    qs = Client.objects.all()
    if query:
        qs = qs.filter(Q(name__icontains=query) | Q(apartment_number__icontains=query) | Q(id__icontains=query))
    
    if status_filter:
        if status_filter == "missing":
            qs = [c for c in qs if c.total_due_now > 0]
        elif status_filter == "paid":
            qs = [c for c in qs if c.total_due_now == 0]
        elif status_filter == "partial":
            qs = [c for c in qs if 0 < c.total_due_now < total_due_component(c)]
    
    return qs


# --------------------
# DASHBOARD / HOME
# --------------------

@login_required(login_url="login")

def dashboard(request):
    today = now().date()
    current_year = today.year
    current_month = today.month

    # Basic aggregates
    clients_qs = Client.objects.all()
    total_clients = clients_qs.count()
    buildings_count = Building.objects.count()

    # Total income = sum of all payments (historic)
    total_income_q = Payment.objects.aggregate(total=Sum('amount'))['total'] or 0
    total_income = float(total_income_q)

    # Expenses total
    total_expenses_q = Expense.objects.aggregate(total=Sum('amount'))['total'] or 0
    total_expenses = float(total_expenses_q)

    # Total missing = sum of debt + current missing for all clients
    total_missing = 0.0
    clients_list = list(clients_qs)
    for c in clients_list:
        total_missing += float(c.total_due_now)

    # Profit
    profit = total_income - total_expenses

    # Top payers / top debtors
    top_payers = sorted(clients_list, key=lambda c: float(c.paid_amount or 0), reverse=True)[:5]
    top_debtors = sorted(clients_list, key=lambda c: float(c.total_due_now or 0), reverse=True)[:5]

    # Recent expenses (5)
    recent_expenses = Expense.objects.order_by('-date')[:5]

    # Collection rate for current month: collected_this_month / expected_this_month
    payments_this_month = Payment.objects.filter(date__year=current_year, date__month=current_month)
    collected_this_month = float(payments_this_month.aggregate(total=Sum('amount'))['total'] or 0.0)
    expected_this_month = sum([float(c.monthly_rent or 0) for c in clients_list])
    collection_rate = (collected_this_month / expected_this_month * 100) if expected_this_month > 0 else 0.0

    # Profit margin (historic)
    profit_margin = (profit / total_income * 100) if total_income > 0 else 0.0

    # Arrears ratio: percent of clients with missing_amount > 0
    arrears_count = sum(1 for c in clients_list if float(c.missing_amount or 0) > 0)
    arrears_ratio = (arrears_count / total_clients * 100) if total_clients > 0 else 0.0

    # Monthly collection trend (last 12 months)
    months = []
    monthly_collected = []
    for i in range(11, -1, -1):
        dt = (today.replace(day=1) - timedelta(days=1)).replace(day=1)  # placeholder
        # compute year/month offset
        y = (today.year * 12 + today.month - 1 - i) // 12
        m = (today.year * 12 + today.month - 1 - i) % 12 + 1
        months.append(f"{calendar.month_abbr[m]} {y}")
        collected = Payment.objects.filter(date__year=y, date__month=m).aggregate(total=Sum('amount'))['total'] or 0
        monthly_collected.append(float(collected))

    # Top debtors chart (labels & values)
    top_debtor_labels = [c.name for c in top_debtors]
    top_debtor_values = [float(c.total_due_now or 0) for c in top_debtors]

    # Prepare context; convert decimals to floats where needed
    context = {
        "buildings": buildings_count,
        "clients_number": total_clients,
        "total_income": total_income,
        "total_missing": float(total_missing),
        "total_expenses": total_expenses,
        "profit": float(profit),
        "collection_rate": round(collection_rate, 2),
        "profit_margin": round(profit_margin, 2),
        "arrears_ratio": round(arrears_ratio, 2),
        "top_paying_clients": top_payers,
        "top_debtors": top_debtors,
        "recent_expenses": recent_expenses,
        # chart data, mark as safe JSON for the template
        "chart_months": mark_safe(json.dumps(months)),
        "chart_monthly_collected": mark_safe(json.dumps(monthly_collected)),
        "chart_top_debtor_labels": mark_safe(json.dumps(top_debtor_labels)),
        "chart_top_debtor_values": mark_safe(json.dumps(top_debtor_values)),
    }

    return render(request, "payments/home.html", context)


# --------------------
# CLIENTS
# --------------------
@login_required(login_url="login")
def clients_view(request):
    query = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "").strip()
    clients = get_clients_queryset(status_filter, query)

    fully_paid_count = sum(1 for c in clients if c.total_due_now == 0)
    pending_count = len(clients) - fully_paid_count
    total_income = sum((c.paid_amount or 0) + (c.advance_amount or 0) for c in clients)
    total_advance = sum(c.advance_amount or 0 for c in clients)
    total_pending = sum(c.total_due_now for c in clients)
    expenses_total = Expense.objects.aggregate(total=Sum("amount"))["total"] or 0
    balance = total_income - total_pending - expenses_total

    top_debtors = sorted(clients, key=lambda c: c.total_due_now, reverse=True)[:5]

    context = {
        "clients": clients,
        "query": query,
        "status_filter": status_filter,
        "total_clients": len(clients),
        "fully_paid_count": fully_paid_count,
        "pending_clients_count": pending_count,
        "total_income": total_income,
        "total_advance": total_advance,
        "total_pending": total_pending,
        "balance": balance,
        "top_debtors": top_debtors,
    }

    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        table_html = render_to_string("payments/clients_table_partial.html", context, request=request)
        return JsonResponse({"table_html": table_html})

    return render(request, "payments/clients.html", context)


@login_required(login_url="login")
def add_client(request):
    buildings = Building.objects.all()
    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        building_id = request.POST.get("building")
        apartment_number = request.POST.get("apartment_number") or None
        floor = request.POST.get("floor") or 0
        monthly_rent = request.POST.get("monthly_rent") or 18000
        advance_amount = request.POST.get("advance_amount") or 0
        water = request.POST.get("water") or 0
        gas = request.POST.get("gas") or 0
        service_charge = request.POST.get("service_charge") or 0

        if not name or not building_id:
            messages.error(request, "Fill all required fields.")
            return render(request, "payments/add_client.html", {"buildings": buildings})

        try:
            floor = int(floor)
            monthly_rent = money(monthly_rent)
            advance_amount = money(advance_amount)
            water = money(water)
            gas = money(gas)
            service_charge = money(service_charge)
        except Exception:
            messages.error(request, "Ensure all numeric fields are valid.")
            return render(request, "payments/add_client.html", {"buildings": buildings})

        building = get_object_or_404(Building, id=building_id)
        Client.objects.create(
            name=name,
            apartment_number=apartment_number,
            floor=floor,
            building=building,
            monthly_rent=monthly_rent,
            advance_amount=advance_amount,
            water=water,
            gas=gas,
            service_charge=service_charge,
        )
        messages.success(request, f"Client '{name}' added successfully!")
        return redirect("clients_page")
    return render(request, "payments/add_client.html", {"buildings": buildings})


@login_required(login_url="login")
def client_detail(request, client_id):
    client = get_object_or_404(Client, id=client_id)
    if request.method == "POST":
        try:
            paid_amount = money(request.POST.get("paid_amount", 0))
            advance_amount = money(request.POST.get("advance_amount", 0))
        except Exception:
            messages.error(request, "Amounts must be valid numbers.")
            return redirect("client_detail", client_id=client.id)

        if paid_amount < 0 or advance_amount < 0:
            messages.error(request, "Amounts must be zero or positive.")
            return redirect("client_detail", client_id=client.id)

        total_payment = paid_amount + advance_amount
        if total_payment > 0:
            with transaction.atomic():
                leftover = client.apply_payment(total_payment)
        messages.success(request, f"{client.name}'s info updated! Debt: ৳{client.debt_amount:.2f}, Paid: ৳{client.paid_amount:.2f}, Advance: ৳{client.advance_amount:.2f}")
        return redirect("client_detail", client_id=client.id)

    return render(request, "payments/client_detail.html", {"client": client})


@login_required(login_url="login")
def edit_client(request, client_id):
    client = get_object_or_404(Client, id=client_id)
    buildings = Building.objects.all()
    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        building_id = request.POST.get("building")
        apartment_number = request.POST.get("apartment_number") or None
        floor = request.POST.get("floor") or 0
        monthly_rent = request.POST.get("monthly_rent") or 15000
        water = request.POST.get("water") or 0
        gas = request.POST.get("gas") or 0
        service_charge = request.POST.get("service_charge") or 0

        if not name or not building_id:
            messages.error(request, "Fill all required fields.")
            return render(request, "payments/edit_client.html", {"client": client, "buildings": buildings})

        try:
            floor = int(floor)
            monthly_rent = money(monthly_rent)
            water = money(water)
            gas = money(gas)
            service_charge = money(service_charge)
        except Exception:
            messages.error(request, "Ensure all numeric fields are valid.")
            return render(request, "payments/edit_client.html", {"client": client, "buildings": buildings})

        building = get_object_or_404(Building, id=building_id)
        client.name = name
        client.apartment_number = apartment_number
        client.floor = floor
        client.building = building
        client.monthly_rent = monthly_rent
        client.water = water
        client.gas = gas
        client.service_charge = service_charge
        client.save()
        messages.success(request, f"Client '{name}' updated successfully!")
        return redirect("client_detail", client_id=client.id)

    return render(request, "payments/edit_client.html", {"client": client, "buildings": buildings})


@login_required(login_url="login")
@require_POST
def delete_client(request, client_id):
    client = get_object_or_404(Client, id=client_id)
    client.delete()
    messages.success(request, "Client deleted!")
    return redirect("clients_page")


# --------------------
# BUILDINGS
# --------------------
@login_required(login_url="login")
def buildings_list(request):
    buildings = Building.objects.all().order_by("name")
    return render(request, "payments/buildings.html", {"buildings": buildings})


@login_required(login_url="login")
def add_building(request):
    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        if not name:
            messages.error(request, "Building name cannot be empty.")
            return render(request, "payments/add_building.html")
        if Building.objects.filter(name__iexact=name).exists():
            messages.error(request, f"A building named '{name}' already exists.")
            return render(request, "payments/add_building.html")
        Building.objects.create(name=name)
        messages.success(request, f"Building '{name}' added successfully!")
        return redirect("buildings_page")
    return render(request, "payments/add_building.html")


@login_required(login_url="login")
def edit_building(request, building_id):
    building = get_object_or_404(Building, id=building_id)
    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        if not name:
            messages.error(request, "Building name cannot be empty.")
            return render(request, "payments/edit_building.html", {"building": building})
        building.name = name
        building.save()
        messages.success(request, f"Building updated to '{name}'!")
        return redirect("buildings_page")
    return render(request, "payments/edit_building.html", {"building": building})


@login_required(login_url="login")
@require_POST
def delete_building(request, building_id):
    building = get_object_or_404(Building, id=building_id)
    building.delete()
    messages.success(request, "Building deleted!")
    return redirect("buildings_page")


# --------------------
# PAYMENTS
# --------------------
@login_required(login_url="login")
@require_POST
def delete_payment(request, payment_id):
    payment = get_object_or_404(Payment, id=payment_id)
    client_id = payment.client.id
    payment.delete()
    messages.success(request, "Payment deleted!")
    return redirect("client_detail", client_id=client_id)

@login_required
@require_POST
def adjust_advance(request, client_id):
    client = get_object_or_404(Client, id=client_id)
    try:
        new_advance = money(request.POST.get("advance_amount", 0))
        if new_advance < 0:
            messages.error(request, "Advance cannot be negative.")
        else:
            client.advance_amount = new_advance
            client.save()
            messages.success(request, f"Advance updated to ৳{new_advance:.2f}")
    except Exception as e:
        messages.error(request, f"Error: {e}")
    return redirect("client_detail", client_id=client.id)

@login_required(login_url="login")
@require_POST
def process_payment(request, client_id):
    client = get_object_or_404(Client, id=client_id)
    try:
        amount = money(request.POST.get("amount", "0.00"))
        month = request.POST.get("month", "")
        leftover = client.apply_payment(amount)
        Payment.objects.create(client=client, amount=amount, month=month)
        return JsonResponse({
            "message": f"✅ Payment applied. Leftover to advance: ৳{leftover:.2f}",
            "paid_amount": float(client.paid_amount),
            "advance_amount": float(client.advance_amount),
            "debt_amount": float(client.debt_amount),
        })
    except Exception as e:
        traceback.print_exc()
        return JsonResponse({"error": str(e)}, status=500)

@login_required(login_url="login")
def add_payment_client(request, client_id):
    client = get_object_or_404(Client, id=client_id)
    if request.method == "POST":
        amount = money(request.POST.get("amount", "0.00"))
        if amount <= 0:
            messages.error(request, "Amount must be positive.")
            return redirect("client_detail", client_id=client.id)

        Payment.objects.create(client=client, amount=amount, month="Manual")
        messages.success(request, f"✅ Payment of ৳{amount} applied to {client.name}.")
        return redirect("client_detail", client_id=client.id)

    return render(request, "payments/add_payment_client.html", {"client": client})

@login_required(login_url="login")
def add_payment_global(request):
    clients = Client.objects.all()

    if request.method == "POST":
        client_id = request.POST.get("client_id")
        amount = money(request.POST.get("amount", "0.00"))

        if not client_id or amount <= 0:
            messages.error(request, "Select a client and enter a valid amount.")
            return redirect("add_payment_global")

        client = get_object_or_404(Client, id=client_id)

        client.apply_payment(amount)  # ✅ Correct — uses your real logic

        messages.success(request, f"✅ Payment of ৳{amount} applied to {client.name}.")
        return redirect("add_payment_global")

    return render(request, "payments/add_payment_global.html", {"clients": clients})

# --------------------
# EXPENSES
# --------------------
@login_required(login_url="login")
def expenses_view(request):
    month_start = date.today().replace(day=1)
    query = request.GET.get("q", "").strip()
    expenses = Expense.objects.filter(date__gte=month_start).order_by("-date")
    if query:
        expenses = expenses.filter(Q(name__icontains=query) | Q(category__icontains=query) | Q(date__icontains=query))

    total_expenses_val = expenses.aggregate(total=Sum("amount"))["total"] or 0
    category_totals = expenses.values("category").annotate(total=Sum("amount")).order_by("-total")

    context = {"expenses": expenses, "category_totals": category_totals, "total_expenses": total_expenses_val}
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return render(request, "payments/_expenses_table.html", context)
    return render(request, "payments/expenses.html", context)


@login_required(login_url="login")
def add_expense(request):
    categories = [c[0] for c in Expense.CATEGORY_CHOICES]
    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        amount_str = (request.POST.get("amount") or "").strip()
        category = (request.POST.get("category") or "").strip()
        if not name or not amount_str:
            messages.error(request, "Provide name and amount.")
            return render(request, "payments/add_expense.html", {"categories": categories})
        try:
            amount = money(amount_str)
            if amount <= 0:
                raise ValueError()
        except Exception:
            messages.error(request, "Enter a valid positive number.")
            return render(request, "payments/add_expense.html", {"categories": categories})
        if category not in categories:
            category = "misc"
        Expense.objects.create(name=name, amount=amount, category=category, date=date.today())
        messages.success(request, "Expense added!")
        return redirect("expenses")
    return render(request, "payments/add_expense.html", {"CATEGORY_CHOICES": Expense.CATEGORY_CHOICES, "categories": categories})


@login_required(login_url="login")
def edit_expense(request, expense_id):
    expense = get_object_or_404(Expense, id=expense_id)
    if request.method == "POST":
        expense.name = request.POST.get("name")
        expense.amount = money(request.POST.get("amount"))
        expense.category = request.POST.get("category")
        expense.date = request.POST.get("date") or date.today()
        expense.notes = request.POST.get("notes")
        expense.save()
        messages.success(request, "Expense updated successfully!")
        return redirect("expenses")
    return render(request, "payments/edit_expense.html", {"expense": expense})


@login_required(login_url="login")
@require_POST
def delete_expense(request, expense_id):
    expense = get_object_or_404(Expense, id=expense_id)
    expense.delete()
    messages.success(request, "Expense deleted!")
    return redirect("expenses")


# --------------------
# RENT UPDATE
# --------------------
@login_required(login_url="login")
@require_POST
@transaction.atomic
def update_rent(request):
    clients = Client.objects.select_for_update().all()
    updated_count, total_unpaid = 0, money(0)
    clients_data = []

    try:
        for client in clients:
            client.apply_monthly_rent(today=date.today())
            if client.debt_amount > 0:
                updated_count += 1
            total_unpaid += client.debt_amount
            clients_data.append({
                "id": client.id,
                "name": client.name,
                "paid_amount": float(client.paid_amount),
                "advance_amount": float(client.advance_amount),
                "debt_amount": float(client.debt_amount),
            })
        return JsonResponse({
            "updated": updated_count,
            "total_unpaid": float(total_unpaid),
            "message": f"✅ Rent updated. Added ৳{float(total_unpaid):.2f} debt for {updated_count} client(s).",
            "clients": clients_data,
        })
    except Exception as e:
        traceback.print_exc()
        return JsonResponse({"error": str(e), "message": "⚠️ Failed to update rent — check server logs."}, status=500)


# --------------------
# REPORTS / SNAPSHOT PAYMENTS
# --------------------
@login_required(login_url="login")
def client_report(request):
    # --- Filters ---
    start_date_str = request.GET.get('start_date')
    end_date_str = request.GET.get('end_date')
    building_filter = request.GET.get('building')
    status_filter = request.GET.get('status')  # 'current', 'arrears'
    search_query = request.GET.get('search', '')

    # default to current month
    today = now().date()
    start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date() if start_date_str else today.replace(day=1)
    end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date() if end_date_str else today

    # --- Base queryset ---
    clients = Client.objects.all()

    if building_filter:
        clients = clients.filter(building__id=building_filter)

    if search_query:
        clients = clients.filter(Q(name__icontains=search_query) | Q(phone__icontains=search_query) | Q(email__icontains=search_query))

    # --- Build report data dynamically ---
    report_data = []
    for client in clients:
        payments = Payment.objects.filter(client=client, date__gte=start_date, date__lte=end_date)
        total_paid = payments.aggregate(Sum('amount'))['amount__sum'] or 0
        total_advance = payments.aggregate(Sum('advance_used'))['advance_used__sum'] or 0
        months = max(1, (end_date.year - start_date.year) * 12 + (end_date.month - start_date.month) + 1)
        total_due = client.monthly_rent * months
        missing_amount = max(0, total_due - total_paid - total_advance)
        status = "In Arrear" if missing_amount > 0 else "Current"

        if status_filter:
            if status_filter.lower() == "arrears" and missing_amount == 0:
                continue
            if status_filter.lower() == "current" and missing_amount > 0:
                continue

        report_data.append({
            'client': client,
            'total_paid': total_paid,
            'total_advance': total_advance,
            'missing_amount': missing_amount,
            'status': status,
            'months': months
        })

    # --- Totals ---
    total_collected = sum([r['total_paid'] + r['total_advance'] for r in report_data])
    total_expected = sum([r['months'] * r['client'].monthly_rent for r in report_data])
    total_debt = sum([r['missing_amount'] for r in report_data])
    total_clients = len(report_data)
    clients_in_arrears = len([r for r in report_data if r['missing_amount'] > 0])

    context = {
        'report_data': report_data,
        'totals': {
            'collected': total_collected,
            'expected': total_expected,
            'debt': total_debt,
            'clients': total_clients,
            'arrears': clients_in_arrears
        },
        'filters': {
            'start_date': start_date,
            'end_date': end_date,
            'building': building_filter,
            'status': status_filter,
            'search': search_query
        },
        'buildings': Building.objects.all()
    }

    return render(request, 'payments/client_report.html', context)

from django.http import HttpResponse
import csv
# --- CSV Export ---
@login_required(login_url="login")
def export_client_report_csv(request):
    def parse_date(date_str):
        if not date_str:
            return None

        # Try default YYYY-MM-DD
        try:
            return datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            pass

        # Try formats like "Nov. 1, 2025" or "Nov 1, 2025"
        try:
            cleaned = date_str.replace(".", "")
            return datetime.strptime(cleaned, "%b %d, %Y").date()
        except ValueError:
            pass

        raise ValueError(f"Invalid date format: {date_str}")

    start_date_str = request.GET.get('start_date')
    end_date_str = request.GET.get('end_date')
    building_filter = request.GET.get('building')
    status_filter = request.GET.get('status')
    search_query = request.GET.get('search', '')

    today = now().date()
    start_date = parse_date(start_date_str) or today.replace(day=1)
    end_date = parse_date(end_date_str) or today

    clients = Client.objects.all()

    def is_valid_uuid(val):
        try:
            UUID(str(val))
            return True
        except:
            return False

    if building_filter and building_filter != "None" and is_valid_uuid(building_filter):
        clients = clients.filter(building__id=building_filter)

    if search_query:
        clients = clients.filter(
            Q(name__icontains=search_query) |
            Q(phone__icontains=search_query) |
            Q(email__icontains=search_query)
        )

    report_data = []
    for client in clients:
        payments = Payment.objects.filter(client=client, date__gte=start_date, date__lte=end_date)
        total_paid = payments.aggregate(Sum('amount'))['amount__sum'] or 0
        total_advance = payments.aggregate(Sum('advance_used'))['advance_used__sum'] or 0

        months = max(1, (end_date.year - start_date.year) * 12 + (end_date.month - start_date.month) + 1)
        total_due = client.monthly_rent * months
        missing_amount = max(0, total_due - total_paid - total_advance)
        status = "In Arrear" if missing_amount > 0 else "Current"

        if status_filter:
            if status_filter.lower() == "arrears" and missing_amount == 0:
                continue
            if status_filter.lower() == "current" and missing_amount > 0:
                continue

        report_data.append({
            'Client Name': client.name,
            'Building': client.building.name if client.building else '',
            'Phone': getattr(client, 'phone', ''),
            'Email': getattr(client, 'email', ''),
            'Monthly Rent': client.monthly_rent,
            'Months': months,
            'Total Paid': total_paid,
            'Advance Used': total_advance,
            'Missing Amount': missing_amount,
            'Status': status,
        })

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="client_report_{today}.csv"'

    if report_data:
        writer = csv.DictWriter(response, fieldnames=report_data[0].keys())
        writer.writeheader()
        writer.writerows(report_data)
    else:
        writer = csv.writer(response)
        writer.writerow(['No data available'])

    return response



# --------------------
# IMPORTS FILES
# --------------------
import pandas as pd
import io

# pip install pandas openpyxl
# pip install openpyxl xlrd
# Detect and clean up messy excel sheets

@login_required(login_url="login")
def import_excel(request):
    if request.method == "POST" and request.FILES.get("file"):
        file = request.FILES["file"]
        ext = file.name.split(".")[-1].lower()
        if ext not in ["xls", "xlsx"]:
            messages.error(request, "⚠️ Only Excel files (.xls/.xlsx) are allowed.")
            return redirect("import_excel")
        try:
            df = read_excel_smart(file)
            request.session["excel_preview"] = df.to_dict(orient="records")
            request.session.modified = True
            messages.success(request, f"✅ {len(df)} rows loaded. Preview below.")
            return redirect("preview_excel")
        except Exception as e:
            messages.error(request, f"⚠️ Failed to read file: {e}")
            return redirect("import_excel")
    return render(request, "payments/import_excel.html")


# ----------------------------
# Preview
# ----------------------------

@login_required(login_url="login")
def preview_excel(request):
    data = request.session.get("excel_preview", [])
    if not data:
        messages.error(request, "⚠️ No Excel preview found. Upload first.")
        return redirect("import_excel")

    columns = list(data[0].keys()) if data else []
    preview_data = data[:50]  # limit for performance

    context = {"columns": columns, "preview_data": preview_data}
    return render(request, "payments/preview_excel.html", context)


# ----------------------------
# Confirm import
# ----------------------------
from django.utils import timezone
import json
@login_required(login_url="login")
def confirm_excel_import(request):
    data = request.session.get("excel_preview", [])
    if not data:
        messages.error(request, "⚠️ No data to import.")
        return redirect("import_excel")

    from .models import Client, Building, Payment, PaymentLog
    from decimal import Decimal

    try:
        for row in data:
            building_name = row.get("Building", "Unknown")
            building, _ = Building.objects.get_or_create(name=building_name)

            client_name = row.get("Rentee_Name", "Unknown")
            client, _ = Client.objects.get_or_create(name=client_name, building=building)

            # numeric columns
            def dec(col):
                val = row.get(col, "0")
                try:
                    return Decimal(val)
                except:
                    return Decimal("0.00")

            client.advance_amount = dec("Advance")
            client.paid_amount = dec("Rent")
            client.gas = dec("Gas")
            client.water = dec("Water")
            client.service_charge = dec("Service Charge")
            client.save()

            # record payment if paid_amount or advance > 0
            if client.paid_amount > 0 or client.advance_amount > 0:
                Payment.objects.create(
                    client=client,
                    amount=client.paid_amount + client.advance_amount,
                    month="Imported",
                    advance_used=client.advance_amount,
                )
                PaymentLog.objects.create(
                    client=client,
                    name=f"Imported payment for {client.name}",
                    amount=client.paid_amount + client.advance_amount,
                )

        del request.session["excel_preview"]
        messages.success(request, f"✅ Imported {len(data)} rows successfully!")
    except Exception as e:
        messages.error(request, f"⚠️ Failed to import Excel: {e}")

    return redirect("import_excel")



# --------------------

