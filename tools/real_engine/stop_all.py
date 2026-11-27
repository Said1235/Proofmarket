import os, signal
me = os.getpid(); killed = []
for pid in filter(str.isdigit, os.listdir("/proc")):
    pid = int(pid)
    if pid == me: continue
    try: cmd = open(f"/proc/{pid}/cmdline","rb").read().decode(errors="ignore").replace("\x00"," ")
    except Exception: continue
    if (cmd.startswith("python fake_openai.py") or "genvm-modules llm" in cmd or "genvm-modules manager" in cmd) and "stop_all" not in cmd:
        os.kill(pid, signal.SIGKILL); killed.append((pid, cmd[:60]))
print("killed:", killed)
