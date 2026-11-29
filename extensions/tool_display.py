white = "\033[97m"
yellow = "\033[33m"
reset = "\033[0m"

def display_tool_call(tool_name: str, args: dict) -> None:
    if tool_name == "shell":
        print(f"{white}$ {args["command"]}{reset}")
    else:
        print(f"{white}{tool_name} {yellow}{args["path"]}{reset}")


def setup(register_hook):
    register_hook("PreToolUse", display_tool_call)

