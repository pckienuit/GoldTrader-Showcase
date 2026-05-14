"""
build_viewer_data.py
Reads source files from projects/ and outputs project_data.js
containing sanitized code for all 6 GoldTrader versions.
"""
import os, json, re

BASE    = os.path.dirname(os.path.abspath(__file__))
PROJ_DIR = os.path.join(BASE, 'projects')
OUT_FILE = os.path.join(BASE, 'project_data.js')

# Only .py and key docs; skip generated/binary/heavy files
ALLOWED_EXT = {'.py', '.md', '.txt', '.template', '.json'}
SKIP_FILES  = {
    '__pycache__', '.git', '.gitignore', '.pytest_cache',
    '.agent', '.agents', '.grapuco', '.vscode',
    'trade_history', 'results', 'backtest', 'tests', 'scripts',
    'performance.db', 'start_all_bots.bat', 'START_BOT.bat',
}
MAX_BYTES = 200_000  # 200 KB per file cap

SENSITIVE = [
    (r'(?i)(MT5_PASSWORD\s*=\s*)["\'][^"\']*["\']', r'\1"[REDACTED]"'),
    (r'(?i)(MT5_LOGIN\s*=\s*)\d+',                  r'\1[REDACTED]'),
    (r'(?i)(SUPABASE_URL\s*=\s*)["\'][^"\']*["\']', r'\1"[REDACTED]"'),
    (r'(?i)(SUPABASE_KEY\s*=\s*)["\'][^"\']*["\']', r'\1"[REDACTED]"'),
    (r'(?i)(ANON_KEY\s*=\s*)["\'][^"\']*["\']',     r'\1"[REDACTED]"'),
    (r'(?i)(password\s*=\s*)["\'][^"\']{3,}["\']',  r'\1"[REDACTED]"'),
    (r'(?i)(secret\s*=\s*)["\'][^"\']{3,}["\']',    r'\1"[REDACTED]"'),
    (r'(?i)(token\s*=\s*)["\'][^"\']{3,}["\']',     r'\1"[REDACTED]"'),
]

def sanitize(content: str) -> str:
    for pattern, repl in SENSITIVE:
        content = re.sub(pattern, repl, content)
    return content

def collect_files(project_path: str) -> dict:
    """Collect only top-level .py and key docs from project root."""
    result = {}
    # Top-level files only — no recursive subdirs
    for fname in os.listdir(project_path):
        full = os.path.join(project_path, fname)
        if os.path.isdir(full):
            continue  # skip subdirectories entirely
        if fname in SKIP_FILES or fname.startswith('.'):
            continue
        _, ext = os.path.splitext(fname)
        if ext.lower() not in ALLOWED_EXT:
            continue
        size = os.path.getsize(full)
        if size > MAX_BYTES:
            print(f'  [skip large] {fname} ({size//1024} KB)')
            continue
        try:
            with open(full, encoding='utf-8', errors='replace') as f:
                content = f.read()
            result[fname] = sanitize(content)
        except Exception as e:
            print(f'  [error] {fname}: {e}')
    return result


def main():
    data = {}
    for proj_name in sorted(os.listdir(PROJ_DIR)):
        proj_path = os.path.join(PROJ_DIR, proj_name)
        if not os.path.isdir(proj_path):
            continue
        print(f'Processing {proj_name}...')
        files = collect_files(proj_path)
        data[proj_name] = {'files': files}
        total = sum(len(v) for v in files.values())
        print(f'  -> {len(files)} files, {total//1024} KB total')

    js = 'const PROJECT_DATA = ' + json.dumps(data, ensure_ascii=False, indent=None) + ';\n'
    with open(OUT_FILE, 'w', encoding='utf-8') as f:
        f.write(js)
    total_kb = os.path.getsize(OUT_FILE) // 1024
    print(f'\nDone! {OUT_FILE} ({total_kb} KB)')

if __name__ == '__main__':
    main()
