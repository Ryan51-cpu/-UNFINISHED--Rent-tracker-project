from django.contrib import admin
from .models import Client, Building, Payment, Expense

# Register your models here.
admin.site.register(Client)
admin.site.register(Building)
admin.site.register(Payment)
admin.site.register(Expense)

admin.site.site_header = "Rent Tracker Admin"
admin.site.site_title = "Rent Tracker Admin Portal"
admin.site.index_title = "Welcome to the Rent Tracker Admin Portal"

