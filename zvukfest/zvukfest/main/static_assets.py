"""Cache public frontend assets without caching accounts, API or HTML pages."""
import re

from django.utils.cache import patch_cache_control
from django.views.static import serve


def frontend_asset(request, path, document_root):
    response = serve(request, path, document_root=document_root)
    if response.status_code in (200, 304):
        # Build output has a content hash in its filename. Source files remain
        # available for existing database image paths and older deployments.
        versioned = bool(re.search(r'\.[0-9a-f]{12}\.(?:css|js|webp|woff2)$', path))
        if versioned:
            patch_cache_control(response, public=True, max_age=31536000, immutable=True)
        else:
            patch_cache_control(response, public=True, max_age=3600)
    return response
