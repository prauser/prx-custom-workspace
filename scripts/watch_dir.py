"""Watch a directory for deletion. Logs timestamp + stack trace of the deleter."""
import os
import time
import sys
from pathlib import Path
from datetime import datetime

target = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/sbx-work/jira-tools")
log_file = os.path.expanduser("~/sbx-work/ovdr-workplace/.dir-watch.log")

print(f"Watching: {target}")
print(f"Log file: {log_file}")
print("Press Ctrl+C to stop.\n")

existed = Path(target).exists()
if not existed:
    print(f"WARNING: {target} does not exist right now. Will watch for creation + deletion.")

while True:
    now_exists = Path(target).exists()

    if existed and not now_exists:
        ts = datetime.now().isoformat()
        msg = f"[{ts}] DELETED: {target}"
        print(msg)

        # Try to find who did it via /proc
        procs = []
        try:
            for pid in os.listdir("/proc"):
                if not pid.isdigit():
                    continue
                try:
                    cmdline = Path(f"/proc/{pid}/cmdline").read_text().replace("\x00", " ").strip()
                    cwd = os.readlink(f"/proc/{pid}/cwd")
                    if "jira-tools" in cmdline or "jira-tools" in cwd:
                        procs.append(f"  PID {pid}: cwd={cwd} cmd={cmdline[:200]}")
                except (PermissionError, FileNotFoundError, OSError):
                    pass
        except Exception:
            pass

        with open(log_file, "a") as f:
            f.write(msg + "\n")
            if procs:
                f.write("Suspicious processes:\n")
                for p in procs:
                    f.write(p + "\n")
                    print(p)
            else:
                f.write("No suspicious processes found at time of deletion.\n")
                print("No suspicious processes found.")
            f.write("\n")

    if not existed and now_exists:
        ts = datetime.now().isoformat()
        msg = f"[{ts}] CREATED: {target}"
        print(msg)
        with open(log_file, "a") as f:
            f.write(msg + "\n")

    existed = now_exists
    time.sleep(1)
