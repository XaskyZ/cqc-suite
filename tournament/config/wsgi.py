# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import os
from django.core.wsgi import get_wsgi_application
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
application = get_wsgi_application()
