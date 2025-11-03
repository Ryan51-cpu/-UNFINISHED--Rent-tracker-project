from django.core.management.base import BaseCommand
from payments.models import Payment, ClientMonthly, Client
from django.db.models import Sum
from datetime import datetime
from decimal import Decimal

class Command(BaseCommand):
    help = "Backfill monthly client snapshots into ClientMonthly and Payment tables"

    def handle(self, *args, **options):
        self.stdout.write("Starting backfill...")

        payments = (
            Payment.objects.values("client_id", "date__year", "date__month")
            .annotate(total_paid=Sum("amount"))
        )

        for row in payments:
            client_id = row["client_id"]
            year = row["date__year"]
            month = row["date__month"]
            total_paid = row["total_paid"] or Decimal("0.00")
            client = Client.objects.get(id=client_id)

            rent_due = (
                client.calculate_total_rent
                if hasattr(client, "calculate_total_rent")
                else client.rent_amount
            )

            cm, _ = ClientMonthly.objects.get_or_create(
                client=client,
                year=year,
                month=month,
                defaults={
                    "rent_due": rent_due,
                    "total_paid": total_paid,
                    "advance_used": Decimal("0.00"),
                    "missing_amount": max(Decimal("0.00"), Decimal(rent_due) - total_paid),
                },
            )

            # ✅ Also record a snapshot Payment
            Payment.objects.get_or_create(
                client=client,
                month=f"{year}-{str(month).zfill(2)}",
                defaults={
                    "amount": total_paid,
                    "is_snapshot": True,
                    "amount_paid": total_paid,
                    "advance_used": Decimal("0.00"),
                },
            )

        self.stdout.write(self.style.SUCCESS("✅ Backfill complete and snapshot payments created!"))
