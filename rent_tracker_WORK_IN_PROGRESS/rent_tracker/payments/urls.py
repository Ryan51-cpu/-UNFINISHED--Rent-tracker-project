from django.urls import path
from . import views
from django.contrib.auth import views as auth_views


from django.urls import path
from django.contrib.auth import views as auth_views
from . import views

urlpatterns = [
    # Auth
    path('login/', auth_views.LoginView.as_view(template_name='auth/login.html'), name='login'),
    path('logout/', views.logout_view, name='logout_view'),

    # Dashboard / Home
    path('', views.dashboard, name='home'),

    # Clients
    path('clients/', views.clients_view, name='clients_page'),
    path('clients/add/', views.add_client, name='add_client'),
    path('clients/<int:client_id>/', views.client_detail, name='client_detail'),
    path('clients/<int:client_id>/edit/', views.edit_client, name='edit_client'),
    path('clients/<int:client_id>/delete/', views.delete_client, name='delete_client'),
    path("export-client-report/", views.export_client_report_csv, name="export_client_report_csv"),



    # Buildings
    # Buildings
    path('buildings/', views.buildings_list, name='buildings_page'),
    path('buildings/add/', views.add_building, name='add_building'),
    path('buildings/<uuid:building_id>/edit/', views.edit_building, name='edit_building'),
    path('buildings/<uuid:building_id>/delete/', views.delete_building, name='delete_building'),

    path('clients/<int:client_id>/adjust-advance/', views.adjust_advance, name='adjust_advance'),

    # Payments
    path('payments/<uuid:payment_id>/delete/', views.delete_payment, name='delete_payment'),
    path('client/<int:client_id>/add-payment/', views.add_payment_client, name='add_payment_client'),
    # Global / dashboard
    path('add-payment/', views.add_payment_global, name='add_payment_global'),
    path('update-rent/', views.update_rent, name='update_rent'),

    # Expenses
    path('expenses/', views.expenses_view, name='expenses'),
    path("expenses/<int:expense_id>/", views.edit_expense, name="edit_expense"),
    path('expenses/add/', views.add_expense, name='add_expense'),
    path('expenses/<int:expense_id>/delete/', views.delete_expense, name='delete_expense'),
    
    # Payment Logs
    path("client-report/", views.client_report, name="client_report"),
    

    path('upload-excel/', views.import_excel, name='upload_excel'),
    path('import-excel/', views.import_excel, name='import_excel'),
    path("import-excel/", views.import_excel, name="import_excel"),
    path("preview-excel/", views.preview_excel, name="preview_excel"),
    path("confirm-excel-import/", views.confirm_excel_import, name="confirm_excel_import"),
]

