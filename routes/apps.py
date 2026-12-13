"""
App configuration for routes app.
"""
from django.apps import AppConfig


class RoutesConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'routes'
    verbose_name = 'Fuel Route Optimizer'

    def ready(self):
        # Import signals if any
        pass