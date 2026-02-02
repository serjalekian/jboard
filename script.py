#!/usr/bin/env python3
import subprocess
import shutil
import sys
import tty
import termios
import re
import json
import os
import time

CACHE_FILE = os.path.expanduser("~/.cache/jira-board-user.json")
CACHE_TTL = 86400

STATUSES = [
    ("New/Reopened", ["New", "NEW", "Reopened"]),
    ("In Progress", ["In Progress"]),
    ("Review", ["In Review", "Review"]),
    ("Ready", ["Ready"]),
    ("Testing", ["Testing", "TESTING", "testingblocked"]),
    ("Waiting QA", ["waitingQA", "waitingautoqa"]),
    ("Waiting For Somebody", [
        "waitingcontent", "waitingDesign", "waitingdev", "WaitingDevDiscussion",
        "waitingexternalparty", "WaitingMobile", "WaitingOPS", "WaitingPM",
        "WaitingOtherTicketsReleased", "WaitingSupport"
    ]),
    ("Released", ["released"]),
]

COLORS = {
    "reset": "\033[0m",
    "bold": "\033[1m",
    "dim": "\033[2m",
    "cyan": "\033[36m",
    "yellow": "\033[33m",
    "green": "\033[32m",
    "magenta": "\033[35m",
    "blue": "\033[34m",
    "red": "\033[31m",
    "white": "\033[97m",
    "inverse": "\033[7m",
}

STATUS_COLORS = {
    "New/Reopened": "cyan",
    "In Progress": "yellow",
    "Review": "magenta",
    "Ready": "green",
    "Testing": "yellow",
    "Waiting QA": "blue",
    "Waiting For Somebody": "red",
    "Released": "green",
}

def run_cmd(cmd, shell=False):
    return subprocess.run(cmd, capture_output=True, text=True, shell=shell)

def load_cache():
    try:
        if os.path.exists(CACHE_FILE):
            with open(CACHE_FILE) as f:
                cache = json.load(f)
            if time.time() - cache.get('ts', 0) < CACHE_TTL:
                return cache
    except:
        pass
    return None

def save_cache(my_name, my_squad, project):
    try:
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
        with open(CACHE_FILE, 'w') as f:
            json.dump({'name': my_name, 'squad': my_squad, 'project': project, 'ts': time.time()}, f)
    except:
        pass

def get_issues():
    try:
        from concurrent.futures import ThreadPoolExecutor
        
        cache = load_cache()
        my_name = cache.get('name') if cache else None
        my_squad = cache.get('squad') if cache else None
        project = cache.get('project') if cache else None
        
        def run_base_query():
            return run_cmd("jira issue list -a$(jira me) --plain --columns=key,status,summary --no-headers", shell=True)
        
        def run_squad_query():
            if my_name and my_squad and project:
                cmd = f'''jira issue list --jql 'project = {project} AND Squad = "{my_squad}" AND status not in (Released, "Won'"'"'t fix", Duplicate)' --plain --columns=key,status,assignee,summary --no-headers --paginate 0:100'''
                return run_cmd(cmd, shell=True)
            return None
        
        if my_name and my_squad and project:
            with ThreadPoolExecutor(max_workers=2) as executor:
                future1 = executor.submit(run_base_query)
                future2 = executor.submit(run_squad_query)
                result = future1.result()
                result2 = future2.result()
        else:
            result = run_base_query()
            result2 = None
        
        base_issues = []
        keys = []
        for line in result.stdout.strip().split("\n"):
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) >= 2:
                key = parts[0].strip()
                keys.append(key)
                base_issues.append({
                    "key": key,
                    "status": parts[1].strip(),
                    "summary": parts[2].strip() if len(parts) > 2 else ""
                })
        
        if not keys:
            return base_issues
        
        if not (my_name and my_squad and project):
            for key in keys:
                info = run_cmd(f"jira issue view {key} --raw", shell=True)
                if info.returncode != 0:
                    continue
                try:
                    data = json.loads(info.stdout)
                    if not my_name:
                        my_name = data.get('fields', {}).get('assignee', {}).get('displayName')
                    if not project:
                        project = data.get('fields', {}).get('project', {}).get('key')
                    squad = data.get('fields', {}).get('customfield_10396', {})
                    if squad and squad.get('value'):
                        my_squad = squad.get('value')
                        break
                except:
                    continue
            
            if my_name and my_squad and project:
                save_cache(my_name, my_squad, project)
            
            cmd = f'''jira issue list --jql 'project = {project} AND Squad = "{my_squad}" AND status not in (Released, "Won'"'"'t fix", Duplicate)' --plain --columns=key,status,assignee,summary --no-headers --paginate 0:100'''
            result2 = run_cmd(cmd, shell=True)
        
        if not (my_name and my_squad and project):
            return base_issues
        
        cmd = f'''jira issue list --jql 'project = {project} AND Squad = "{my_squad}" AND status not in (Released, "Won'"'"'t fix", Duplicate)' --plain --columns=key,status,assignee,summary --no-headers --paginate 0:100'''
        result2 = run_cmd(cmd, shell=True)
        
        base_by_key = {issue["key"]: issue for issue in base_issues}
        seen = set(base_by_key.keys())
        issues = list(base_issues)
        
        for line in result2.stdout.strip().split("\n"):
            if not line.strip() or my_name not in line:
                continue
            parts = line.split("\t")
            key = parts[0].strip() if parts else ""
            status = parts[1].strip() if len(parts) > 1 else ""
            summary = ""
            for p in parts[2:]:
                p = p.strip()
                if p and p != my_name:
                    summary = p
            if key in base_by_key and not base_by_key[key]["summary"] and summary:
                base_by_key[key]["summary"] = summary
            elif key and key not in seen:
                seen.add(key)
                issues.append({
                    "key": key,
                    "status": status,
                    "summary": summary
                })
        
        return issues
    except Exception as e:
        print(f"Error: {e}")
        return []

def truncate(text, max_len):
    if max_len <= 3:
        return text[:max_len]
    return text if len(text) <= max_len else text[:max_len-3] + "..."

def visible_len(text):
    return len(re.sub(r'\033\[[0-9;]*m', '', text))

def pad_cell(text, width):
    return text + " " * max(0, width - visible_len(text))

def get_key():
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == '\x1b':
            ch2 = sys.stdin.read(1)
            if ch2 == '[':
                ch3 = sys.stdin.read(1)
                return {'A': 'up', 'B': 'down', 'C': 'right', 'D': 'left'}.get(ch3, ch)
        return {'q': 'quit', '\x03': 'quit', '\r': 'enter', '\n': 'enter', 'o': 'open', 'v': 'view', 'r': 'refresh'}.get(ch, ch)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)

def open_issue(key):
    run_cmd(["jira", "open", key])

def view_issue(key):
    print("\033[2J\033[H", end="")
    subprocess.run(["jira", "issue", "view", key])
    print(f"\n{COLORS['dim']}Press any key to return...{COLORS['reset']}")
    get_key()

def render_board(issues, selected_idx, flat_issues):
    c = COLORS
    print("\033[2J\033[H", end="")
    
    term_width = shutil.get_terminal_size().columns
    num_cols = 4
    col_width = (term_width - num_cols - 1) // num_cols
    
    columns = {name: [] for name, _ in STATUSES}
    for issue in issues:
        for col_name, status_list in STATUSES:
            if issue["status"] in status_list:
                columns[col_name].append(issue)
                break
    
    print(f"{c['bold']}  JIRA Board {c['reset']}{c['dim']}│ ↑↓ navigate │ Enter/o: open │ v: view │ r: refresh │ q: quit{c['reset']}\n")
    
    for row_start in range(0, len(STATUSES), num_cols):
        row_statuses = STATUSES[row_start:row_start + num_cols]
        
        header = ""
        for col_name, _ in row_statuses:
            color = STATUS_COLORS.get(col_name, "white")
            count = len(columns[col_name])
            title = truncate(f" {col_name} ({count})", col_width)
            header += pad_cell(f"{c[color]}{c['bold']}{title}{c['reset']}", col_width) + "│"
        print(header)
        print("─" * (col_width * len(row_statuses) + len(row_statuses)))
        
        max_issues = max((len(columns[name]) for name, _ in row_statuses), default=1) or 1
        
        for i in range(max_issues):
            cell_lines = []
            for col_name, _ in row_statuses:
                col_issues = columns[col_name]
                if i < len(col_issues):
                    issue = col_issues[i]
                    key = issue["key"]
                    summary = issue["summary"]
                    is_selected = selected_idx < len(flat_issues) and flat_issues[selected_idx]["key"] == key
                    
                    first_line_width = col_width - len(key) - 3
                    lines = []
                    
                    if len(summary) <= first_line_width:
                        if is_selected:
                            lines.append(f"{c['inverse']} {key} {summary}{c['reset']}")
                        else:
                            lines.append(f" {c['cyan']}{key}{c['reset']} {c['dim']}{summary}{c['reset']}")
                    else:
                        first_part = summary[:first_line_width]
                        rest = summary[first_line_width:]
                        
                        if is_selected:
                            lines.append(f"{c['inverse']} {key} {first_part}{c['reset']}")
                        else:
                            lines.append(f" {c['cyan']}{key}{c['reset']} {c['dim']}{first_part}{c['reset']}")
                        
                        wrap_width = col_width - 2
                        while rest:
                            chunk = rest[:wrap_width]
                            rest = rest[wrap_width:]
                            if is_selected:
                                lines.append(f"{c['inverse']} {chunk}{c['reset']}")
                            else:
                                lines.append(f" {c['dim']}{chunk}{c['reset']}")
                    
                    cell_lines.append(lines)
                else:
                    cell_lines.append([""])
            
            max_lines = max(len(cl) for cl in cell_lines)
            for line_idx in range(max_lines):
                line = ""
                for cl in cell_lines:
                    if line_idx < len(cl):
                        line += pad_cell(cl[line_idx], col_width) + "│"
                    else:
                        line += " " * col_width + "│"
                print(line)
        print()
    
    if selected_idx < len(flat_issues):
        sel = flat_issues[selected_idx]
        print(f"{c['cyan']}{sel['key']}{c['reset']} {c['dim']}({sel['status']}){c['reset']}")
        print(sel['summary'])

def build_flat_list(issues):
    columns = {name: [] for name, _ in STATUSES}
    for issue in issues:
        for col_name, status_list in STATUSES:
            if issue["status"] in status_list:
                columns[col_name].append(issue)
                break
    return [issue for col_name, _ in STATUSES for issue in columns[col_name]]

def main():
    print(f"{COLORS['bold']}Loading Jira board...{COLORS['reset']}")
    issues = get_issues()
    
    if not issues:
        print("No issues found.")
        return
    
    flat_issues = build_flat_list(issues)
    selected_idx = 0
    
    while True:
        render_board(issues, selected_idx, flat_issues)
        key = get_key()
        
        if key == 'quit':
            print("\033[2J\033[H", end="")
            break
        elif key == 'up':
            selected_idx = max(0, selected_idx - 1)
        elif key == 'down':
            selected_idx = min(len(flat_issues) - 1, selected_idx + 1)
        elif key in ('enter', 'open') and flat_issues:
            open_issue(flat_issues[selected_idx]["key"])
        elif key == 'view' and flat_issues:
            view_issue(flat_issues[selected_idx]["key"])
        elif key == 'refresh':
            print(f"\033[2J\033[H{COLORS['bold']}Refreshing...{COLORS['reset']}")
            issues = get_issues()
            flat_issues = build_flat_list(issues)
            selected_idx = min(selected_idx, max(0, len(flat_issues) - 1))

if __name__ == "__main__":
    main()
