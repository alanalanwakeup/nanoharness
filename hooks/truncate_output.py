import sys
import json

limit = 2000

message = json.load(sys.stdin)

tool_name = message["tool_name"]
output = message["output"]

if tool_name == "read" and len(output) > limit:
    omitted = len(output) - limit
    preview = output[:limit] + f"\n[已省略 {omitted} 个字符]"
    json.dump(preview, sys.stdout)

