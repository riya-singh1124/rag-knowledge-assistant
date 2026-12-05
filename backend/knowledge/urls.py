from django.urls import path

from . import views

urlpatterns = [
    path("ping/", views.PingView.as_view(), name="ping"),
    path("health/", views.HealthView.as_view(), name="health"),
    path("config/", views.ConfigView.as_view(), name="config"),
    path("documents/", views.DocumentListCreateView.as_view(), name="document-list"),
    path("documents/<uuid:pk>/", views.DocumentDetailView.as_view(), name="document-detail"),
    path("documents/<uuid:pk>/chunks/", views.DocumentChunksView.as_view(), name="document-chunks"),
    path("query/", views.QueryView.as_view(), name="query"),
    path("query-logs/", views.QueryLogListView.as_view(), name="query-logs"),
    path("metrics/", views.MetricsView.as_view(), name="metrics"),
]
