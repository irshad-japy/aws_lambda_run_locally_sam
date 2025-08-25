import os, json, sys
import debugpy

# 1) Debugger
debug_port = int(os.getenv("DEBUG_PORT", "5678"))
debugpy.listen(("0.0.0.0", debug_port))
print(f"[dev] Waiting for VS Code to attach on port {debug_port}...")
debugpy.wait_for_client()
print("[dev] Debugger attached.")

# 2) Make sure we can import your lambda module from /workspace/src
SRC_PATH = os.getenv("SRC_PATH", "/workspace/src")
if SRC_PATH not in sys.path:
    sys.path.insert(0, SRC_PATH)

from lambda_function import lambda_handler  # your file: src/lambda_function.py

# 3) Load a local event (SQS-style by default)
EVENT_PATH = os.getenv("EVENT_PATH", "/workspace/src/event.json")
if os.path.exists(EVENT_PATH):
    with open(EVENT_PATH, "r", encoding="utf-8") as f:
        event = json.load(f)
else:
    # Minimal SQS event fallback
    event = {
        "Records": [
            {
                "messageId": "dev-msg-1",
                "body": json.dumps({"transId": "123456"}),  # customize
            }
        ]
    }

# 4) Run the handler
print("[dev] Invoking lambda_handler...")
resp = lambda_handler(event, context=None)
print("[dev] Handler response:", resp)
