"""Build small, content-versioned assets offline; no server or tests are started.

Run after editing frontend CSS/JS/images. Originals remain editable and old
generated files remain available to browsers holding a previously loaded page.
Dependencies: requirements-assets.txt.
"""
import hashlib
import io
import re
from pathlib import Path

from PIL import Image, ImageOps
import tinycss2

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / 'zvukfest/zvukfest/frontend'
# Only selectors belonging to other pages are excluded from the homepage.
# Shared rules, breakpoints, keyboard states and the dynamic cart are retained.
OTHER_PAGE = re.compile(r'^\.(?:program|artist|form|contacts|map|table|ticket|account|legal|page-hero)(?:[-_\s.:#>\[]|s\b|$)')


def emit(folder, stem, suffix, content):
    digest = hashlib.sha256(content).hexdigest()[:12]
    relative = f'{folder}/{stem}.{digest}.{suffix}'
    path = FRONTEND / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return relative


def compact(tokens):
    """Remove comments/formatting while preserving strings and calc spaces."""
    tokens = [t for t in tokens if t.type != 'comment']
    result = []
    for i, token in enumerate(tokens):
        if token.type == 'whitespace':
            before = tokens[i - 1] if i else None
            after = tokens[i + 1] if i + 1 < len(tokens) else None
            if not before or not after:
                continue
            if any(t.type == 'literal' and t.value in ':;,' for t in (before, after)):
                continue
            result.append(' ')
        elif token.type in ('{} block', '[] block', '() block'):
            delimiters = {'{} block': ('{', '}'), '[] block': ('[', ']'), '() block': ('(', ')')}
            left, right = delimiters[token.type]
            result.append(left + compact(token.content) + right)
        elif token.type == 'function':
            result.append(token.name + '(' + compact(token.arguments) + ')')
        else:
            result.append(token.serialize())
    return ''.join(result)


def stylesheet(text, homepage=False):
    result = []
    for rule in tinycss2.parse_stylesheet(text, skip_comments=True, skip_whitespace=True):
        if rule.type == 'qualified-rule':
            # Current source selectors have no comma-bearing :is()/:not().
            selectors = tinycss2.serialize(rule.prelude).strip().split(',')
            if homepage:
                selectors = [s for s in selectors if not OTHER_PAGE.match(s.strip())]
            if selectors:
                result.append(','.join(s.strip() for s in selectors) + '{' + compact(rule.content) + '}')
        elif rule.type == 'at-rule' and rule.lower_at_keyword == 'media':
            nested = stylesheet(tinycss2.serialize(rule.content), homepage)
            if nested:
                result.append('@media ' + compact(rule.prelude) + '{' + nested + '}')
        elif rule.type == 'at-rule':
            result.append('@' + rule.at_keyword + ' ' + compact(rule.prelude) +
                          ('{' + compact(rule.content) + '}' if rule.content is not None else ';'))
        else:
            raise ValueError(f'Invalid CSS: {rule}')
    return ''.join(result)


def image_variants(source):
    with Image.open(FRONTEND / source) as original:
        picture = ImageOps.exif_transpose(original).convert('RGB')
        widths = sorted({min(w, picture.width) for w in (480, 960, 1440)})
        variants = []
        for width in widths:
            height = round(picture.height * width / picture.width)
            resized = picture.resize((width, height), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            resized.save(buffer, format='WEBP', quality=80, method=6)
            if len(buffer.getvalue()) >= (FRONTEND / source).stat().st_size:
                buffer = io.BytesIO()
                resized.save(buffer, format='WEBP', quality=72, method=6)
            url = emit('img/optimized', f'{Path(source).stem}-{width}', 'webp', buffer.getvalue())
            variants.append((url, width, height))
        print(f'{source}: {(FRONTEND / source).stat().st_size // 1024} KiB -> '
              f'{(FRONTEND / variants[-1][0]).stat().st_size // 1024} KiB (largest WebP)')
        return variants


def attribute(tag, name, value):
    pattern = rf'\s{re.escape(name)}="[^"]*"'
    tag = re.sub(pattern, '', tag)
    return tag[:-1] + f' {name}="{value}">'


def main():
    # Existing database records keep img/ticket.svg. Version its displayed URL
    # whenever the SVG changes so browsers do not reuse the previous artwork.
    placeholder_hash = hashlib.sha256((FRONTEND / 'img/ticket.svg').read_bytes()).hexdigest()[:12]
    api_source = FRONTEND / 'js/api.js'
    api_text = api_source.read_text(encoding='utf-8')
    api_text = re.sub(r"const DEFAULT_TICKET_IMAGE = '[^']+';",
                      f"const DEFAULT_TICKET_IMAGE = '/img/ticket.svg?v={placeholder_hash}';", api_text)
    api_source.write_text(api_text, encoding='utf-8', newline='\n')
    css = '\n'.join((FRONTEND / f'css/{name}.css').read_text(encoding='utf-8')
                    for name in ('fonts', 'global', 'style'))
    def local_font(match):
        source = FRONTEND / match.group(1)
        return 'url(/' + emit('css/built', source.stem, 'woff2', source.read_bytes()) + ')'
    css = re.sub(r'url\(/(css/fonts/[\w-]+\.woff2)\)', local_font, css)
    bundles = {home: emit('css/built', 'home' if home else 'site', 'css',
                         stylesheet(css, home).encode('utf-8')) for home in (True, False)}
    images = {}
    for page in sorted(FRONTEND.glob('*.html')):
        text = page.read_text(encoding='utf-8')
        def replace_image(match):
            tag = match.group(0)
            original = re.search(r'data-source-image="([^"]+)"', tag) or re.search(r'src="([^"]+)"', tag)
            if not original:
                return tag
            source = original.group(1)
            if not re.fullmatch(r'img/[\w-]+\.(?:jpg|png)', source):
                return tag
            if source not in images:
                images[source] = image_variants(source)
            variants = images[source]
            hero = 'festival-hero__image' in tag
            slider = 'festival-slide' in text[max(0, match.start() - 65):match.start()]
            sizes = '100vw' if hero else ('(min-width: 1280px) 1200px, 94vw' if slider else '(min-width: 768px) 45vw, 92vw')
            for key, value in {
                'data-source-image': source, 'src': variants[-1][0],
                'srcset': ', '.join(f'{url} {width}w' for url, width, _ in variants),
                'sizes': sizes, 'width': variants[-1][1], 'height': variants[-1][2],
                'loading': 'eager' if hero else 'lazy', 'decoding': 'async',
            }.items():
                tag = attribute(tag, key, value)
            if hero:
                tag = attribute(tag, 'fetchpriority', 'high')
            return tag
        text = re.sub(r'<img\b[^>]*>', replace_image, text)
        def replace_script(match):
            tag = match.group(0)
            source_match = re.search(r'data-source-script="([^"]+)"', tag) or re.search(r'src="(js/[^"?]+)', tag)
            if not source_match:
                return tag
            source = source_match.group(1)
            path = FRONTEND / source
            url = emit('js/built', path.stem, 'js', path.read_bytes())
            tag = attribute(tag, 'src', url)
            tag = attribute(tag, 'data-source-script', source)
            if not re.search(r'\sdefer(?:\s|>)', tag):
                tag = tag[:-1] + ' defer>'
            return tag
        text = re.sub(r'<script\b[^>]*>', replace_script, text)
        # Rebuild only our stylesheet links; keep metadata and other head markup.
        text = re.sub(r'\s*<link\b[^>]*href="(?:css/(?:fonts|global|style)\.css[^" ]*|css/built/[^" ]+|https://fonts\.(?:googleapis|gstatic)\.com[^" ]*)"[^>]*>', '', text)
        bundle = bundles[page.name == 'index.html']
        text = text.replace('</head>', f'  <link rel="stylesheet" href="{bundle}">\n</head>')
        page.write_text(text, encoding='utf-8', newline='\n')
    for home, bundle in bundles.items():
        print(f'{bundle}: {(FRONTEND / bundle).stat().st_size} bytes')


if __name__ == '__main__':
    main()
