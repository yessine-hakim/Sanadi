from django.urls import path

from .glucose_views import (
    GlucoseDetailView,
    GlucoseImportUndoView,
    GlucoseImportView,
    GlucoseView,
    LabTrendsView,
)
from .views import (
    DashboardMyPatientsView,
    DashboardOverviewView,
    MonitoringAlertsView,
    MonitoringDiseaseProgressionView,
    MonitoringProgressionSummaryView,
    MonitoringRiskStratificationView,
    MonitoringScreeningHistoryView,
    MonitoringTimelineView,
    PatientLabResultsView,
    PatientMedicationsView,
    RefreshRiskView,
)

urlpatterns = [
    path("monitoring/alerts", MonitoringAlertsView.as_view(), name="monitoring-alerts"),
    path("monitoring/refresh-risk", RefreshRiskView.as_view(), name="monitoring-refresh-risk"),
    path("monitoring/timeline", MonitoringTimelineView.as_view(), name="monitoring-timeline"),
    path("monitoring/progression", MonitoringProgressionSummaryView.as_view(), name="monitoring-progression"),
    path("monitoring/risk-stratification", MonitoringRiskStratificationView.as_view(), name="monitoring-risk-stratification"),
    path("monitoring/screening-history", MonitoringScreeningHistoryView.as_view(), name="monitoring-screening-history"),
    path("monitoring/disease-progression", MonitoringDiseaseProgressionView.as_view(), name="monitoring-disease-progression"),
    path("glucose", GlucoseView.as_view(), name="glucose"),
    path("glucose/<int:pk>", GlucoseDetailView.as_view(), name="glucose-detail"),
    path("glucose/import", GlucoseImportView.as_view(), name="glucose-import"),
    path("glucose/import/<uuid:batch>", GlucoseImportUndoView.as_view(), name="glucose-import-undo"),
    path("lab-trends", LabTrendsView.as_view(), name="lab-trends"),
    path("lab-results", PatientLabResultsView.as_view(), name="monitoring-lab-results"),
    path("medications", PatientMedicationsView.as_view(), name="monitoring-medications"),
    path("dashboard/overview", DashboardOverviewView.as_view(), name="dashboard-overview"),
    path("dashboard/my-patients", DashboardMyPatientsView.as_view(), name="dashboard-my-patients"),
]
