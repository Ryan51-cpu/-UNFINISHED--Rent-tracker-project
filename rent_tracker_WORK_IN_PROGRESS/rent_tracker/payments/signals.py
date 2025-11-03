# payments/signals.py

from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .models import Payment, ClientMonthly, Client
from datetime import datetime
from decimal import Decimal
from django.db.models import Sum

@receiver(post_save, sender=Payment)
def update_monthly_snapshot_on_payment_save(sender, instance, created, **kwargs):
    """
    Whenever a Payment is saved, update or create the ClientMonthly snapshot for that client/month/year.
    """
    pay = instance
    year = pay.date.year
    month = pay.date.month
    client = pay.client

    cm, _ = ClientMonthly.objects.get_or_create(client=client, year=year, month=month)
    # recompute totals from Payment model so it's reliable for concurrent changes
    agg = client.payments.filter(date__year=year, date__month=month).aggregate(total=Sum("amount"))
    total_paid = agg["total"] or Decimal("0.00")

    # rent_due should be current calculate_total_rent (snapshot approximate)
    rent_due =  client.total_rent

    # We cannot safely determine how much "advance" was applied unless you record it in Payment.
    # If you want to track advance usage, record it in Payment or PaymentLog (new field).
    advance_used = Decimal("0.00")

    missing = max(Decimal("0.00"), Decimal(rent_due) - total_paid - advance_used)

    cm.rent_due = rent_due
    cm.total_paid = total_paid
    cm.advance_used = advance_used
    cm.missing_amount = missing
    cm.save()


@receiver(post_delete, sender=Payment)
def update_monthly_snapshot_on_payment_delete(sender, instance, **kwargs):
    """Recalc or delete snapshot when a payment is deleted."""
    pay = instance
    year = pay.date.year
    month = pay.date.month
    client = pay.client
    try:
        cm = ClientMonthly.objects.get(client=client, year=year, month=month)
        # recompute
        agg = client.payments.filter(date__year=year, date__month=month).aggregate(total=Sum("amount"))
        total_paid = agg["total"] or Decimal("0.00")
        cm.total_paid = total_paid
        cm.missing_amount = max(Decimal("0.00"), Decimal(cm.rent_due) - total_paid - cm.advance_used)
        cm.save()
    except ClientMonthly.DoesNotExist:
        pass

@receiver(post_save, sender=Payment)
def update_monthly_snapshot(sender, instance, **kwargs):
    year = instance.date.year
    month = instance.date.month

    cm, _ = ClientMonthly.objects.get_or_create(
        client=instance.client,
        year=year,
        month=month,
    )

    cm.total_paid = (
        cm.total_paid + Decimal(instance.amount)
    )
    cm.advance_used = (
        cm.advance_used + Decimal(instance.advance_used)
    )
    cm.missing_amount = max(
        Decimal("0.00"), Decimal(cm.rent_due) - cm.total_paid
    )

    cm.save()