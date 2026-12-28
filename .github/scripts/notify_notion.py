"""Add one Notion database page per sync, summarizing new upstream commits.
Usage: python3 -I notify_notion.py <repo_dir> <old_sha> <new_sha> <report.md>
Env: NOTION_TOKEN (required), NOTION_DATABASE_ID (optional, defaults to heo's DB). Set DRY_RUN=1 to print the payload instead.
"""
import json, os, re, subprocess, sys, urllib.request

repo, old, new, report_path = sys.argv[1:5]
report = open(report_path, encoding='utf-8').read()

def git(*a):
    return subprocess.run(['git', '-C', repo, *a], capture_output=True, text=True).stdout.strip()

commits = git('log', '--format=%H%x09%cI%x09%s', f'{old}..{new}').splitlines()
latest_sha, latest_date, latest_msg = commits[0].split('\t', 2)
count = len(commits)

per_file = re.findall(r'^## (\S+): (\d+) param changes', report, re.M)
param_changes = sum(int(n) for _, n in per_file)
changed_files = [f"{f.split('/')[0]} {n}개" for f, n in per_file if int(n)]

def pick(items, limit):
    """Join up to limit items, dropping repeats and saying how many were left out."""
    items = list(dict.fromkeys(items))
    more = f" 외 {len(items) - limit}개" if len(items) > limit else ""
    return "; ".join(items[:limit]) + more

def short(value):
    """Lists can run over several lines in the report, and addresses are long: the page body has them in full."""
    return "(긴 값)" if len(value) > 40 or value.endswith('[') else value

# "- Name: old -> new" entries sit only in the param sections; list defaults can span lines.
groups = {k: [] for k in ("점수", "켜짐", "꺼짐", "켜진 채 추가", "꺼진 채 추가", "값 변경", "그 밖에 추가", "없어짐")}
count_only = ("그 밖에 추가", "없어짐")
in_params = False
entries, current = [], None
for line in report.splitlines() + ['## ']:
    if line.startswith('## ') or (in_params and re.match(r'- \w+: ', line)):
        if current:
            entries.append('\n'.join(current))
        current = None
    if line.startswith('## '):
        in_params = bool(re.match(r'## \S+: \d+ param changes', line))
    elif in_params and re.match(r'- \w+: ', line):
        current = [line]
    elif current is not None:
        current.append(line)
for entry in entries:
    m = re.match(r'- (\w+): (.*?) -> (.*)\Z', entry, re.S)
    if not m:
        continue
    name, before, after = (s.strip() for s in m.groups())
    if after.endswith(' [WEIGHT]'):
        groups["점수"].append(f"{name}: {before} -> {after[:-len(' [WEIGHT]')]}")
    elif after == '∅':
        groups["없어짐"].append(name)
    elif after == 'true':
        groups["켜진 채 추가" if before == '∅' else "켜짐"].append(name)
    elif after == 'false':
        groups["꺼진 채 추가" if before == '∅' else "꺼짐"].append(name)
    elif before == '∅':
        groups["그 밖에 추가"].append(name)
    else:
        groups["값 변경"].append(f"{name}: {short(before)} -> {short(after)}")

def build_summary(detailed):
    text = f"새 커밋 {count}건, 파라미터 변경 {param_changes}개"
    if changed_files:
        text += " (" + ", ".join(changed_files) + ")"
    for label, items in groups.items():
        if items:
            text += f" | {label} {len(set(items))}개" if (not detailed) or label in count_only else f" | {label}: {pick(items, 8)}"
    return text

title = f"커밋 {count}건 · 파라미터 {param_changes}개 변경 · {latest_msg[:60]}"
summary = build_summary(True)
if len(summary) > 1900:
    summary = build_summary(False)
summary = summary[:1900]
url = (f"https://github.com/xai-org/x-algorithm/commit/{latest_sha}" if count == 1
       else f"https://github.com/xai-org/x-algorithm/compare/{old[:12]}...{new[:12]}")

chunks = [report[i:i + 1900] for i in range(0, len(report), 1900)][:90]
children = [{"object": "block", "type": "code", "code": {"language": "markdown",
             "rich_text": [{"type": "text", "text": {"content": c}}]}} for c in chunks]

payload = {
    "parent": {"database_id": os.environ.get('NOTION_DATABASE_ID') or '42178036ac8381c9b96bdba058a3d5ee'},
    "properties": {
        "커밋": {"title": [{"text": {"content": title}}]},
        "날짜": {"date": {"start": latest_date}},
        "링크": {"url": url},
        "SHA": {"rich_text": [{"text": {"content": latest_sha[:12]}}]},
        "가중치 변경": {"checkbox": param_changes > 0},
        "변경 요약": {"rich_text": [{"text": {"content": summary}}]},
        "상태": {"select": {"name": "새 커밋"}},
    },
    "children": children,
}

if os.environ.get('DRY_RUN'):
    print(json.dumps(payload, ensure_ascii=False, indent=1)[:3000]); sys.exit(0)

req = urllib.request.Request('https://api.notion.com/v1/pages', data=json.dumps(payload).encode(),
    headers={'Authorization': f"Bearer {os.environ['NOTION_TOKEN']}",
             'Notion-Version': '2022-06-28', 'Content-Type': 'application/json'}, method='POST')
try:
    with urllib.request.urlopen(req) as r:
        print('Notion page created:', json.load(r).get('url'))
except urllib.error.HTTPError as e:
    print('Notion error', e.code, e.read().decode()); sys.exit(1)
