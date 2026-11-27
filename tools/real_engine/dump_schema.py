import os, asyncio, json, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gvm_harness as h
from pathlib import Path
dep, call = asyncio.run(h.deploy_then_call(Path(sys.argv[1]).read_bytes()))
print("deploy:", dep.result_kind.name, "| get-schema:", call.result_kind.name)
schema = json.loads(call.result_data) if isinstance(call.result_data, str) else call.result_data
json.dump(schema, open(sys.argv[2], "w"), indent=1, sort_keys=True)
print("ctor:", schema["ctor"])
for name, m in sorted(schema["methods"].items()):
    params = ", ".join(f"{p[0]}:{p[1]}" for p in m.get("params", []))
    print(f"  {'view ' if m.get('readonly') else 'write'} {name}({params}) -> {m.get('ret')}")
