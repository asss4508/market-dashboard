"""Only copy deliberately public website files to the hosting artifact."""
from pathlib import Path
from hashlib import sha256
import json
import subprocess
import shutil

ROOT = Path(__file__).resolve().parents[1]
target = ROOT / '_site'
if target.exists() and any(target.iterdir()):
    raise SystemExit('Build directory must be empty; use a fresh checkout for release packaging.')
target.mkdir(exist_ok=True)
for path in (ROOT / 'data').rglob('*.json'):
    text = path.read_text(encoding='utf-8')
    if 'stock.naver.com' in text or ('etf-history' in path.parts and ('naver' in path.parts or '0191B0' in path.parts)):
        raise SystemExit('Restricted ETF source found in public data.')
for name in ('index.html', 'app.js', 'style.css'):
    shutil.copy2(ROOT / name, target / name)
for name in ('ui', 'lib', 'vendor', 'data'):
    source = ROOT / name
    if source.exists():
        shutil.copytree(source, target / name, dirs_exist_ok=True)
(target / '.nojekyll').write_text('', encoding='utf-8')
imports = {}
for module in sorted((target / 'ui').glob('*.mjs')):
    url = './' + module.relative_to(target).as_posix()
    version = sha256(module.read_bytes()).hexdigest()[:16]
    imports[url] = f'{url}?v={version}'
index = target / 'index.html'
html = index.read_text(encoding='utf-8')
for asset in ('app.js', 'style.css', 'ui/etf-holdings.css', 'ui/etf-intelligence.css', 'ui/etf-performance.css'):
    digest = sha256((target / asset).read_bytes()).hexdigest()[:16]
    html = html.replace(f'"{asset}"', f'"{asset}?v={digest}"')
import_map = json.dumps({'imports': imports})
index.write_text(html.replace('<head>', f'<head>\n  <script type="importmap">{import_map}</script>', 1), encoding='utf-8')
groups = {
    'market': ('dashboard', 'intraday-status', 'breadth-averages'),
    'etf': ('etf-changes', 'etf-returns', 'etf-overlap', 'etf-managers', 'etf-intelligence', 'etf-capital', 'etf-signal-study'),
    'us': ('us-derivatives',),
}
versions = {}
versions['dataTree'] = subprocess.check_output(
    ['git', 'rev-parse', 'HEAD:data'], cwd=ROOT, text=True).strip()
for group, files in groups.items():
    digest = sha256()
    for name in files:
        digest.update(sha256((target / 'data' / (name + '.json')).read_bytes()).digest())
    versions[group] = digest.hexdigest()
(target / 'data' / 'publication.json').write_text(json.dumps(versions), encoding='utf-8')
for path in target.rglob('*'):
    assert not any(part.startswith('.env') or part in ('outputs', 'work', '.git') for part in path.relative_to(target).parts)
print('Public site artifact ready.')
