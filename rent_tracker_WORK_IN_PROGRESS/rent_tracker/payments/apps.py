from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'payments'



# payments/apps.py
from django.apps import AppConfig

class PaymentsConfig(AppConfig):
    name = "payments"

    def ready(self):
        # import signals
        import payments.signals  # noqa
