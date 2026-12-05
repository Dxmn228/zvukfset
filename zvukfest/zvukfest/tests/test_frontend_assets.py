"""Static delivery checks; no network or production database needed."""
from django.conf import settings
import pytest

# Exercise the real middleware chain against the isolated test database.
pytestmark = pytest.mark.django_db


def test_versioned_assets_are_cached_for_a_year(client):
    for folder, pattern in [('css/built', 'home.*.css'), ('js/built', 'api.*.js'),
                            ('img/optimized', 'festival-hero-stage-v2-1440.*.webp'),
                            ('css/built', 'manrope-cyrillic.*.woff2')]:
        paths = list((settings.FRONTEND_DIR / folder).glob(pattern))
        assert paths, f'Missing built assets: {folder}/{pattern}'
        for path in paths:
            response = client.get('/' + path.relative_to(settings.FRONTEND_DIR).as_posix())
            assert response.status_code == 200
            assert response['Cache-Control'] == 'public, max-age=31536000, immutable'
            assert not response.cookies
            response.close()


def test_original_assets_have_short_cache_and_support_revalidation(client):
    response = client.get('/img/logo.svg')
    assert response.status_code == 200
    assert response['Cache-Control'] == 'public, max-age=3600'
    modified = response['Last-Modified']
    response.close()
    response = client.get('/img/logo.svg', HTTP_IF_MODIFIED_SINCE=modified)
    assert response.status_code == 304
    assert response['Cache-Control'] == 'public, max-age=3600'


def test_homepage_is_not_cached_like_public_assets(client):
    response = client.get('/')
    assert response.status_code == 200
    assert 'immutable' not in response.get('Cache-Control', '')
    assert 'public' not in response.get('Cache-Control', '')
