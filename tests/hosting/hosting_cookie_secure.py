"""Focused HTTPS cookie checks; no orders, browser or load testing."""
def test_csrf_cookie_secure_only(site):
    response = site.request('/tickets.html')
    assert response.status == 200
    cookie = site.cookie('csrftoken')
    assert cookie is not None, 'CSRF cookie was not issued'
    assert cookie.secure, 'CSRF cookie is missing Secure'


def test_session_cookie_secure_only(site):
    # Search stores its history in the session, without creating an account/order.
    response = site.request('/api/search?q=cookie-secure-check')
    assert response.status == 200
    cookie = site.cookie('sessionid')
    assert cookie is not None, 'Session cookie was not issued'
    assert cookie.secure, 'Session cookie is missing Secure'
