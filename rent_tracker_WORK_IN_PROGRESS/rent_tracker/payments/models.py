from decimal import Decimal
import uuid
from django.db import models
from django.utils import timezone
from datetime import date

# --------------------
# HELPER FUNCTIONS
# --------------------

def generate_uuid():
    return uuid.uuid4()

# --------------------
# BUILDING
# --------------------
class Building(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255, unique=True)

    def __str__(self):
        return self.name


# --------------------
# CLIENT / TENANT
# --------------------
class Client(models.Model):
    id = models.AutoField(primary_key=True, editable=False)
    name = models.CharField(max_length=255)
    building = models.ForeignKey(Building, on_delete=models.CASCADE)
    floor = models.IntegerField(blank=True, null=True, default=0)
    apartment_number = models.CharField(max_length=50, default='Unknown', null=True, blank=True)

    # Financials
    monthly_rent = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('18000.00'))
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    advance_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    debt_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    last_update = models.DateField(default=timezone.now)
    months_missed = models.IntegerField(default=0)

    # Utilities
    water = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    gas = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    service_charge = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))

    def __str__(self):
        return f"{self.name} - Apt {self.apartment_number}"

    # --------------------
    # PROPERTIES
    # --------------------
    @property
    def total_rent(self):
        """Total rent including utilities."""
        return self.monthly_rent + self.water + self.gas + self.service_charge

    @property
    def missing_amount(self):
        """Amount due for current month after payments and advance."""
        total_paid = self.paid_amount + self.advance_amount
        return max(Decimal('0.00'), self.total_rent - total_paid)

    @property
    def total_due_now(self):
        """Debt + current missing amount."""
        return self.debt_amount + self.missing_amount

    @property
    def payment_status(self):
        """Return 'Current' or 'In Arrear'."""
        return "In Arrear" if self.missing_amount > 0 else "Current"

    # --------------------
    # METHODS
    # --------------------
    @staticmethod
    def months_between(d1, d2):
        """Return full months between two dates."""
        if not d1 or not d2:
            return 0
        return (d2.year - d1.year) * 12 + (d2.month - d1.month)

    def apply_payment(self, amount, date=None):
        """Apply a payment to debt, current month, then advance."""
        from payments.models import Payment  # avoid circular import

        if date is None:
            date = timezone.now().date()

        amount = Decimal(str(amount))
        remaining = amount
        advance_used = Decimal('0.00')

        # 1) pay existing debt
        if self.debt_amount > 0 and remaining > 0:
            used = min(self.debt_amount, remaining)
            self.debt_amount -= used
            remaining -= used

        # 2) pay current month
        current_due_without_advance = max(Decimal('0.00'), self.total_rent - self.paid_amount)

        if remaining > 0:
            if remaining < current_due_without_advance and self.advance_amount > 0:
                needed = current_due_without_advance - remaining
                use_from_advance = min(self.advance_amount, needed)
                advance_used = use_from_advance
                self.advance_amount -= use_from_advance
                remaining += use_from_advance

            to_paid = min(current_due_without_advance, remaining)
            self.paid_amount += to_paid
            remaining -= to_paid

        # 3) leftover -> advance
        if remaining > 0:
            self.advance_amount += remaining
            remaining = Decimal('0.00')

        # save client
        self.save()

        # record payment
        month_label = date.strftime("%Y-%m")
        payment = Payment.objects.create(
            client=self,
            amount=amount,
            date=date,
            month=month_label,
            advance_used=advance_used
        )

        return payment

    def apply_monthly_rent(self, today=None):
        """Roll over unpaid amounts to debt and reset paid_amount for new month."""
        today = today or timezone.now().date()
        months_passed = self.months_between(self.last_update, today)
        months_passed = max(1, months_passed)

        total_due = self.total_rent * months_passed
        remaining_due = total_due - self.advance_amount - self.paid_amount

        if remaining_due < 0:
            # extra goes to advance
            self.advance_amount = -remaining_due
            self.debt_amount += Decimal('0.00')
        else:
            self.debt_amount += remaining_due
            self.advance_amount = Decimal('0.00')

        self.paid_amount = Decimal('0.00')
        self.last_update = today
        self.save()
        return remaining_due

    def current_due(self):
        """Current month's due before adding to debt."""
        return self.missing_amount


# --------------------
# MONTHLY SNAPSHOT
# --------------------
class ClientMonthly(models.Model):
    client = models.ForeignKey(Client, related_name="monthly_snapshots", on_delete=models.CASCADE)
    year = models.IntegerField()
    month = models.IntegerField()  # 1..12
    rent_due = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    total_paid = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    advance_used = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    missing_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    last_updated = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("client", "year", "month")
        ordering = ["client__name", "-year", "-month"]

    def recalc(self):
        """Recalculate all fields based on current Payment history."""
        self.rent_due = self.client.total_rent
        q = self.client.payments.filter(date__year=self.year, date__month=self.month)
        paid_sum = q.aggregate(total=models.Sum("amount"))["total"] or Decimal('0.00')
        self.total_paid = paid_sum
        self.advance_used = q.aggregate(total=models.Sum("advance_used"))["total"] or Decimal('0.00')
        self.missing_amount = max(Decimal('0.00'), self.rent_due - self.total_paid - self.advance_used)
        self.save()

    def __str__(self):
        return f"{self.client.name} - {self.year}-{self.month:02d}"


# --------------------
# PAYMENT
# --------------------
class Payment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    date = models.DateField(default=timezone.now)
    month = models.CharField(max_length=20)
    advance_used = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))

    def __str__(self):
        return f"{self.client.name} - {self.month} ({self.amount})"


# --------------------
# EXPENSE
# --------------------
class Expense(models.Model):
    CATEGORY_CHOICES = [
        ("repair", "Repair"),
        ("loan_repayment", "Loan Repayment"),
        ("grocery", "Grocery"),
        ("internet", "Internet"),
        ("medicine_dad", "Medicine Dad"),
        ("medicine_mom", "Medicine Mom"),
        ("medicine_bappy_family", "Medicine Bappy & Family"),
        ("maintenance_repair", "Maintenance and Repair"),
        ("gas", "Gas"),
        ("water", "Water"),
        ("electricity", "Electricity"),
        ("salary", "Salary"),
        ("misc", "MISC"),
        ("car", "Car"),
        ("petty_cash", "Petty Cash"),
        ("monthly_allowance", "Monthly Allowance"),
        ("bill_pay", "Bill Pay"),
    ]

    name = models.CharField(max_length=100)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, blank=True, null=True)
    date = models.DateField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} - {self.amount}৳"


# --------------------
# PAYMENT LOG (optional, audit purposes)
# --------------------
class PaymentLog(models.Model):
    id = models.AutoField(primary_key=True, editable=False)
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="payment_logs")
    name = models.CharField(max_length=255)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    date = models.DateField(default=timezone.now)
    date_paid = models.DateField(auto_now_add=True)
    note = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"{self.name} - {self.amount}৳"

