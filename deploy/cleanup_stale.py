#!/usr/bin/env python3
"""Clean only OLume/vLLM stale processes matching exact ownership signatures."""
from __future__ import annotations

import os
from pathlib import Path
import signal
import sys
import time

REPO = Path(os.environ.get('OLUME_REPO_DIR') or Path(__file__).resolve().parents[1]).resolve()
BASE = Path(os.environ.get('EXTERNAL_VLLM_DIR') or REPO.parent).resolve()
SERVER_CWD = REPO / 'server'
CLIENT_CWD = REPO / 'client'


def _proc_table():
    rows = {}
    for entry in os.listdir('/proc'):
        if not entry.isdigit():
            continue
        pid = int(entry)
        if pid <= 1:
            continue
        try:
            stat = Path(f'/proc/{pid}/stat').read_text().split()
            ppid = int(stat[3])
            state = stat[2]
            uid = Path(f'/proc/{pid}/status').read_text().split('Uid:')[1].split()[0]
            raw = Path(f'/proc/{pid}/cmdline').read_bytes()
            args = [a.decode('utf-8', 'replace') for a in raw.split(b'\x00') if a]
            try:
                cwd = os.readlink(f'/proc/{pid}/cwd')
            except OSError:
                cwd = ''
        except (OSError, IndexError, ValueError):
            continue
        rows[pid] = (ppid, state, int(uid), args, cwd)
    return rows


def _protected_pids(table):
    keep = {os.getpid()}
    cur = os.getpid()
    while cur in table and cur > 1:
        cur = table[cur][0]
        keep.add(cur)
    return keep


def _descendants(table, roots):
    found = set(roots)
    changed = True
    while changed:
        changed = False
        for pid, (ppid, *_rest) in table.items():
            if ppid in found and pid not in found:
                found.add(pid)
                changed = True
    return found


def _matches(target, args, cwd):
    if not args or '-c' in args:
        return False
    exe_base = os.path.basename(args[0])

    def module_running(module_name):
        if not exe_base.startswith('python'):
            return False
        for idx, a in enumerate(args[:-1]):
            if a == '-m' and args[idx + 1] == module_name:
                return True
        return False

    def model_serving(model_rel):
        is_vllm_bin = 'vllm' in exe_base
        is_python = exe_base.startswith('python')
        if not (is_vllm_bin or is_python):
            return False
        has_serve = 'serve' in args[1:]
        model_args = (model_rel, str(BASE / model_rel))
        has_model = any(m in args[1:] for m in model_args)
        return has_serve and has_model

    if target == 'summary-vllm':
        return model_serving('models/Qwen3.5-4B-AWQ')
    if target == 'asr-vllm':
        return model_serving('models/Qwen3-ASR-1.7B-AWQ-W4A16')
    if target == 'olome':
        if module_running('scripts.start_local') or module_running('model_services.funasr_server') or module_running('model_services.summary_server'):
            return True
        if exe_base.startswith('python') and 'flask' in args[1:]:
            cwd_ok = cwd == str(SERVER_CWD) or cwd.startswith(str(SERVER_CWD) + '/')
            if cwd_ok and '--app' in args:
                idx = args.index('--app')
                if idx + 1 < len(args) and args[idx + 1] in ('app:app', 'gateway.app:app'):
                    return True
        if 'node' in exe_base and any(a == 'node_modules/vite/bin/vite.js' or a.endswith('/node_modules/vite/bin/vite.js') for a in args[1:]):
            return str(CLIENT_CWD) in cwd or any(a.startswith(str(CLIENT_CWD)) for a in args[1:])
    return False


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ('summary-vllm', 'asr-vllm', 'olome'):
        print('usage: cleanup_stale.py <summary-vllm|asr-vllm|olome> [--dry-run]', file=sys.stderr)
        return 2
    target = sys.argv[1]
    dry = '--dry-run' in sys.argv[2:]
    uid = os.getuid()
    table = _proc_table()
    keep = _protected_pids(table)
    roots = {
        pid for pid, (_, state, puid, args, cwd) in table.items()
        if puid == uid and state != 'Z' and _matches(target, args, cwd)
    }
    victims = _descendants(table, roots) - keep
    victims = {
        pid for pid in victims
        if pid in table and table[pid][2] == uid and table[pid][1] != 'Z'
    }
    ordered = sorted(victims)
    if ordered:
        print(f'[cleanup {target}] {"dry-run would clean" if dry else "cleaning"} PIDs: {ordered}', flush=True)
        for pid in ordered[:10]:
            print('  ', pid, ' '.join(table[pid][3])[:120], flush=True)
    if dry or not ordered:
        return 0

    def alive(pid):
        info = _proc_table().get(pid)
        return bool(info and info[1] != 'Z')

    for sig, grace in ((signal.SIGTERM, 8.0), (signal.SIGKILL, 3.0)):
        for pid in sorted(ordered, reverse=True):
            if alive(pid):
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    pass
                except PermissionError as exc:
                    print(f'[cleanup {target}] permission denied on {pid}: {exc}', flush=True)
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline:
            if not any(alive(pid) for pid in ordered):
                break
            time.sleep(0.2)
    remaining = [pid for pid in ordered if alive(pid)]
    if remaining:
        print(f'[cleanup {target}] warning: still alive {remaining}', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
