import os
import json
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, TimeoutError as PlaywrightTimeoutError

from hosting_support import PAGES

pytestmark = pytest.mark.browser


@pytest.fixture
def hosted_page(page, site_url, awake):
    page.set_default_timeout(15000)
    page.set_default_navigation_timeout(30000)
    problems = []
    page.on('pageerror', lambda error: problems.append(str(error)))

    def check_request(request):
        target = urlsplit(request.url)
        if target.scheme == 'http' or target.hostname in ('localhost', '127.0.0.1', '::1'):
            problems.append('Insecure or local resource: ' + target.path)

    def check_response(response):
        target = urlsplit(response.url)
        if target.netloc != urlsplit(site_url).netloc:
            return
        if response.status >= 500 or (target.path.startswith(('/css/', '/js/', '/img/', '/static/')) and response.status >= 400):
            problems.append(f'HTTP {response.status}: {target.path}')

    def check_failure(request):
        target = urlsplit(request.url)
        # Page navigation can cancel pending fetches/resources. Chromium and
        # Firefox use different names for this normal cancellation.
        cancelled = request.failure in ('net::ERR_ABORTED', 'NS_BINDING_ABORTED')
        if target.netloc == urlsplit(site_url).netloc and not cancelled:
            problems.append(f'Failed request: {target.path} ({request.failure})')

    page.on('request', check_request)
    page.on('response', check_response)
    page.on('requestfailed', check_failure)
    yield page
    assert not problems, '\n'.join(problems)


@pytest.mark.parametrize('path', PAGES)
def test_pages_in_real_browser(hosted_page, site_url, path):
    response = hosted_page.goto(site_url + path, wait_until='load')
    assert response.status == 200
    expect(hosted_page.locator('main')).to_be_visible()
    assert hosted_page.title()
    # Below-the-fold images load when scrolled into view. Hidden slides are
    # checked when opened by the slider scenario, not during initial loading.
    for image in hosted_page.locator('img').all():
        if image.is_visible():
            image.scroll_into_view_if_needed()
            hosted_page.wait_for_function('image => image.complete && image.naturalWidth > 0',
                                          arg=image.element_handle())
    if path == '/tickets.html':
        expect(hosted_page.locator('#products-body')).not_to_have_attribute('aria-busy', 'true')
        expect(hosted_page.locator('#products-body')).not_to_contain_text('Не удалось')
        expect(hosted_page.locator('#products-body .ticket-product').first).to_be_visible()


def test_published_pages_use_shared_festival_heroes(hosted_page, site_url):
    expected = {
        '/tickets.html': ('Билеты', '16 июля 2027 · Парк Горького'),
        '/artists.html': ('Артисты', 'Главная сцена · 16 июля 2027'),
        '/cart.html': ('Корзина', 'Ваш выбор'),
        '/privacy.html': ('Политика конфиденциальности', 'Документы сайта'),
        '/terms.html': ('Пользовательское соглашение', 'Документы сайта'),
    }
    for path, (title, eyebrow) in expected.items():
        hosted_page.goto(site_url + path)
        hero = hosted_page.locator('.page-hero')
        expect(hero).to_be_visible()
        expect(hero.get_by_role('heading', level=1)).to_have_text(title)
        expect(hero.locator('.page-hero__eyebrow')).to_have_text(eyebrow)
        assert hero.evaluate('element => parseFloat(getComputedStyle(element).borderRadius)') > 0


def test_published_program_has_all_new_content_blocks(hosted_page, site_url):
    hosted_page.goto(site_url + '/program.html')
    expect(hosted_page.locator('.program-hero')).to_be_visible()
    expect(hosted_page.locator('.program-fact')).to_have_count(3)
    slots = hosted_page.locator('.program-slot')
    expect(slots).to_have_count(4)
    assert slots.locator('time').all_text_contents() == ['18:00', '19:30', '21:00', '22:30']
    assert slots.get_by_role('heading').all_text_contents() == [
        'Шаман', 'Ваня Дмитриенко', 'Стас Михайлов', 'Анна Асти',
    ]
    expect(hosted_page.locator('.program-spaces li')).to_have_count(3)
    expect(hosted_page.locator('.program-note').get_by_role(
        'link', name='Купить билет')).to_have_attribute('href', 'tickets.html')


def test_published_artist_and_legal_cards_are_complete(hosted_page, site_url):
    hosted_page.goto(site_url + '/artists.html')
    cards = hosted_page.locator('.artist')
    expect(cards).to_have_count(4)
    expect(cards.locator('.artist__photo')).to_have_count(4)
    expect(cards.locator('.artist__time')).to_have_count(4)
    expect(cards.get_by_role('link', name='Выбрать билет')).to_have_count(4)
    for image in cards.locator('.artist__photo').all():
        image.scroll_into_view_if_needed()
        hosted_page.wait_for_function('image => image.complete && image.naturalWidth > 0',
                                      arg=image.element_handle())

    for path in ('/privacy.html', '/terms.html'):
        hosted_page.goto(site_url + path)
        document = hosted_page.locator('.legal-page')
        expect(document.locator('.legal-page__notice')).to_contain_text('Учебный проект')
        expect(document.locator('.legal-page__contents li')).to_have_count(6)
        expect(document.locator(':scope > section')).to_have_count(6)


@pytest.mark.parametrize('width', [360, 768, 1440])
@pytest.mark.parametrize('path', ['/', '/tickets.html', '/cart.html', '/privacy.html'])
def test_hosted_responsive_layout(hosted_page, site_url, browser_name, path, width):
    hosted_page.set_viewport_size({'width': width, 'height': 1000})
    hosted_page.goto(site_url + path, wait_until='load')
    hosted_page.evaluate('document.fonts.ready')
    if path == '/tickets.html':
        expect(hosted_page.locator('#products-body')).not_to_have_attribute('aria-busy', 'true')
    overflow = hosted_page.evaluate('document.documentElement.scrollWidth > innerWidth + 1')
    directory = Path('artifacts/hosting/layouts') / browser_name
    directory.mkdir(parents=True, exist_ok=True)
    hosted_page.screenshot(path=str(directory / f'{path.strip("/") or "index"}-{width}.png'), full_page=True)
    assert not overflow, f'Horizontal overflow on {path} at {width}px'


def test_homepage_load_budget(hosted_page, site_url, pytestconfig, record_property, browser_name, awake):
    # Warm server, fresh browser cache. Do not replace full load with DOM-ready
    # or discard third-party resources to make the 3-second requirement pass.
    timeout = False
    pending = {}
    started_at = time.monotonic()

    def started(request):
        pending[id(request)] = (request.url, time.monotonic())

    def finished(request):
        pending.pop(id(request), None)

    hosted_page.on('request', started)
    hosted_page.on('requestfinished', finished)
    hosted_page.on('requestfailed', finished)
    try:
        response = hosted_page.goto(site_url + '/', wait_until='commit')
        assert response is not None and response.status == 200, 'Homepage must return HTTP 200 before measuring load'
        hosted_page.wait_for_load_state('load', timeout=30000)
        hosted_page.wait_for_function('performance.getEntriesByType("navigation")[0].loadEventEnd > 0')
    except PlaywrightTimeoutError:
        timeout = True
    finally:
        hosted_page.remove_listener('request', started)
        hosted_page.remove_listener('requestfinished', finished)
        hosted_page.remove_listener('requestfailed', finished)
    metrics = hosted_page.evaluate('''() => {
        const n = performance.getEntriesByType('navigation')[0];
        const resources = performance.getEntriesByType('resource').map(r => {
            const u = new URL(r.name); return {
                url: u.origin + u.pathname, type: r.initiatorType,
                duration_ms: Math.round(r.duration), end_ms: Math.round(r.responseEnd),
                transfer_bytes: r.transferSize, encoded_bytes: r.encodedBodySize,
                third_party: u.origin !== location.origin
            };
        }).sort((a,b) => b.end_ms - a.end_ms);
        return {ttfb_ms: n ? Math.round(n.responseStart) : null,
            dom_ready_ms: n ? Math.round(n.domContentLoadedEventEnd) : null,
            load_ms: n ? Math.round(n.loadEventEnd) : null, resources};
    }''')
    budget = pytestconfig.getoption('--hosting-load-seconds')
    metrics.update(browser=browser_name, budget_seconds=budget, load_timeout=timeout,
                   server_warmup=awake, browser_cache='fresh',
                   elapsed_seconds=round(time.monotonic() - started_at, 3),
                   pending=[{'url': urlsplit(url)._replace(query='', fragment='').geturl(),
                             'elapsed_seconds': round(time.monotonic() - start, 3)}
                            for url, start in pending.values()])
    directory = Path('artifacts/hosting/performance')
    directory.mkdir(parents=True, exist_ok=True)
    report = directory / f'homepage-{browser_name}.json'
    report.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding='utf-8')
    record_property('homepage_performance_report', str(report))
    assert not timeout, f'Homepage did not finish loading in time. Pending resources: {len(pending)}; details: {report}'
    assert metrics['load_ms'], f'Browser did not report full page load; details: {report}'
    seconds = metrics['load_ms'] / 1000
    record_property('homepage_load_seconds', seconds)
    assert seconds <= budget, (
        f'Homepage load took {seconds:.2f}s (limit {budget:.2f}s; '
        f'TTFB {metrics["ttfb_ms"]}ms, DOM ready {metrics["dom_ready_ms"]}ms). Details: {report}'
    )


def test_native_registration_validation_and_policy_links(hosted_page, site_url):
    hosted_page.goto(site_url + '/tickets.html')
    form = hosted_page.locator('#register')
    assert not form.evaluate('(form) => form.checkValidity()')
    hosted_page.locator('#reg-email').fill('invalid-email')
    assert not hosted_page.locator('#reg-email').evaluate('(input) => input.checkValidity()')
    for name in ('terms', 'privacy'):
        checkbox = hosted_page.locator('#reg-' + name)
        assert checkbox.get_attribute('required') is not None
        link = hosted_page.locator(f'label[for="reg-{name}"] a')
        with hosted_page.expect_popup() as opened:
            link.click()
        popup = opened.value
        popup.wait_for_load_state()
        assert popup.url == site_url + '/' + name + '.html'
        popup.close()
    expect(hosted_page.locator('#reg-email')).to_have_value('invalid-email')


def test_basic_accessibility_and_keyboard(hosted_page, site_url):
    hosted_page.goto(site_url + '/tickets.html')
    assert hosted_page.locator('img:not([alt])').count() == 0
    assert hosted_page.locator('html').get_attribute('lang') == 'ru'
    missing_labels = hosted_page.evaluate('''() => Array.from(document.querySelectorAll('input:not([type=hidden]),textarea,select'))
        .filter(e => !e.labels?.length && !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby')).map(e => e.id)''')
    assert not missing_labels, 'Unlabelled fields: ' + ', '.join(missing_labels)
    hosted_page.locator('#reg-email').focus()
    hosted_page.keyboard.press('Tab')
    expect(hosted_page.locator('#reg-phone')).to_be_focused()
    focus_visible = hosted_page.locator('#reg-phone').evaluate('''e => {
        const s = getComputedStyle(e); return (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) || s.boxShadow !== 'none';
    }''')
    assert focus_visible, 'Keyboard focus must be visible'


def test_admin_login_with_hosting_credentials(hosted_page, site_url):
    email = os.environ.get('HOSTING_ADMIN_EMAIL')
    password = os.environ.get('HOSTING_ADMIN_PASSWORD')
    if not email or not password:
        pytest.skip('Set HOSTING_ADMIN_EMAIL and HOSTING_ADMIN_PASSWORD for admin login check')
    hosted_page.goto(site_url + '/admin/login/')
    hosted_page.locator('#id_username').fill(email)
    hosted_page.locator('#id_password').fill(password)
    hosted_page.locator('input[type=submit]').click()
    expect(hosted_page).to_have_url(site_url + '/admin/')
    response = hosted_page.goto(site_url + '/admin/main/product/add/')
    assert response.status == 200
    expect(hosted_page.locator('#id_name')).to_be_visible()
    # No product is saved; context teardown discards local cookies.
