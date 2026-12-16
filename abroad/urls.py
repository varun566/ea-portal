from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("login/", auth_views.LoginView.as_view(template_name="abroad/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    # Students
    path("applications/", views.my_applications, name="my_applications"),
    path("applications/start/", views.start_application, name="start_application"),
    # Shared, scoped by visible_applications()
    path("applications/<int:pk>/", views.application_detail, name="application_detail"),
    path("applications/<int:pk>/status/", views.change_status, name="change_status"),
    path(
        "applications/<int:pk>/questionnaires/<int:questionnaire_pk>/",
        views.questionnaire,
        name="questionnaire",
    ),
    path("applications/<int:pk>/insurance/", views.upload_certificate, name="upload_certificate"),
    path(
        "applications/<int:pk>/insurance/<int:certificate_pk>/file/",
        views.certificate_file,
        name="certificate_file",
    ),
    path("applications/<int:pk>/ledger/", views.ledger, name="ledger"),
    path("applications/<int:pk>/ledger/post/", views.post_ledger_entry, name="post_ledger_entry"),
    path("applications/<int:pk>/recommend/", views.recommend, name="recommend"),
    path("applications/<int:pk>/advisor/", views.assign_advisor, name="assign_advisor"),
    # Staff
    path("advisees/", views.advisees, name="advisees"),
    path("staff/", views.staff_dashboard, name="staff_dashboard"),
    path("staff/applications/", views.staff_applications, name="staff_applications"),
    path("risk/", views.risk_dashboard, name="risk_dashboard"),
    path("risk/flags/<int:pk>/resolve/", views.resolve_flag, name="resolve_flag"),
    path("risk/certificates/<int:pk>/verify/", views.verify_certificate, name="verify_certificate"),
]
