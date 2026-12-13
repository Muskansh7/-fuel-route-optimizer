"""
ASGI config for fuel_route_optimizer project.

It exposes the ASGI callable as a module-level variable named ``application``.
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fuel_route_optimizer.settings')

application = get_asgi_application()