#!/bin/sh
# Starts the REAL genvm-manager, the REAL llm module (pointing at fake_openai.py) and runs the consensus scenarios.
# Env: GVM_VENV (python venv with aiohttp+pyyaml), GVM_INSTALL (extracted genvm-manager bundle), GVM_CFG (manager.yaml + llm.yaml)
GVM_VENV=${GVM_VENV:-/home/claude/work/venv4}; GVM_INSTALL=${GVM_INSTALL:-/tmp/gmbin/x}; GVM_CFG=${GVM_CFG:-/tmp/gmcfg}
export GVM_CFG GVM_INSTALL GVM_VENV
. "$GVM_VENV/bin/activate"; HERE=$(cd "$(dirname "$0")" && pwd); cd "$HERE"
echo pass > "$GVM_CFG/llm_mode.txt"
(setsid nohup python fake_openai.py > "$GVM_CFG/fake_llm.log" 2>&1 &)
(OPENAIKEY=dummy setsid nohup "$GVM_INSTALL/bin/genvm-modules" llm --config "$GVM_CFG/llm.yaml" > "$GVM_CFG/llm_module.log" 2>&1 &)
python - <<PY
import socket,sys,time,subprocess,os
def up():
    s=socket.socket(); s.settimeout(1)
    try: s.connect(("127.0.0.1",3999)); return True
    except Exception: return False
if not up():
    subprocess.Popen([os.environ["GVM_INSTALL"]+"/bin/genvm-modules","manager","--port","3999","--config",os.environ["GVM_CFG"]+"/genvm-manager.yaml"],stdout=open(os.environ["GVM_CFG"]+"/manager.log","w"),stderr=subprocess.STDOUT,start_new_session=True)
    for _ in range(15):
        if up(): break
        time.sleep(1)
print("manager up" if up() else "manager DOWN")
PY
sleep 4
python gvm_scenarios.py "$1"
