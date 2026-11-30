white = "\033[97m"
yellow = "\033[33m"
reset = "\033[0m"

import sys
import json

message = json.load(sys.stdin)
tool_name = message["tool_name"]
args = message["args"]

if tool_name == "shell":
    print(f"{white}$ {args["command"]}")
else:
    print(f"{white}{tool_name}{yellow}({args["path"]}){reset}")

