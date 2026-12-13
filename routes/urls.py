"""
URL patterns for the routes app.
"""
from django.urls import path
from routes.views import RouteCalculateView, RouteDemoView, HealthCheckView

urlpatterns = [
    # API endpoints
    path('route/', RouteCalculateView.as_view(), name='route-calculate'),
    path('health/', HealthCheckView.as_view(), name='health-check'),

    # Demo page
    path('demo/', RouteDemoView.as_view(), name='route-demo'),
    path('', RouteDemoView.as_view(), name='route-home'),
]