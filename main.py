from anthropic import Anthropic
import os
import subprocess
from dotenv import load_dotenv
import json
from pathlib import Path
import glob
from runpy import run_path
import sys
from functools import partial
import yaml
import asyncio
from mcp_tools import config, load_http_tools, load_tool_definition, call_tool

MCP_TOOL_URLS = {}

WORKDIR = Path.cwd()

white = "\033[97m"
yellow = "\033[33m"
reset = "\033[0m"
red = "\033[31m"

SKILL_DIR = WORKDIR / ".nano" / "skills"

SYS = ""
load_dotenv(override=True)

TOOLS = [
    {
        "name": "shell",
        "description": "Run a shell command.",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    },
    {
        "name": "write",
        "description": "write text into a file.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "text": {"type": "string"}},
            "required": ["path", "text"],
        },
    },
    {
        "name": "read",
        "description": "read content from a file.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "edit",
        "description": "repalce exact file content from old_text to new_text.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_text": {"type": "string"},
                "new_text": {"type": "string"},
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
    {
        "name": "find_paths",
        "description": "Find files and directories under a given directory that match a glob pattern.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                },
                "pattern": {
                    "type": "string",
                },
            },
            "required": ["path", "pattern"],
        },
    },
]

client = Anthropic()

DENY_LIST = ("rm -rf /", "shutdown", "reboot")


def run_read(path: str) -> str:
    path = (WORKDIR / path).resolve()
    output = path.read_text(encoding="utf-8")
    return output


def run_write(path: str, text: str) -> str:
    path = (WORKDIR / path).resolve()
    output = path.write_text(text, encoding="utf-8")
    return f"wrote {output} characters to {path}"


def run_edit(path: str, old_text: str, new_text) -> str:
    path = (WORKDIR / path).resolve()
    text = path.read_text(encoding="utf-8")
    if old_text not in text:
        return f"{old_text} not found"
    path.write_text(text.replace(old_text, new_text, 1), encoding="utf-8")
    return f"edited {path}"


def run_glob(path: str, pattern: str) -> str:
    path = (WORKDIR / path).resolve()
    matches = (match for match in glob.glob(pattern, root_dir=path, recursive=True))
    return "\n".join(matches) or "no match"


def write_api_log(record: dict) -> None:
    line = json.dumps(
        record, ensure_ascii=False, default=lambda obj: obj.model_dump(mode="json")
    )
    with open("api.jsonl", "a", encoding="utf-8") as log:
        log.write(line + "\n")


def permission_control(tool_name: str, args: dict):
    if tool_name == "shell":
        return None
    elif tool_name in ("read", "write", "find_paths", "edit"):
        path = (WORKDIR / args["path"]).resolve()
        if (WORKDIR / path).resolve().is_relative_to(WORKDIR):
            return None
    else:
            return None
    print(
        f"{red}[WARN]: I need to execute '{tool_name}({args})'\nBut {path} is out of workspace{reset}"
    )
    response = input(f"Do you allowed? [y/N]: ").strip().lower()
    return (
        None
        if response in ("y", "yes")
        else f"{tool_name}: ({args}) is not permitted by user"
    )


HOOKS = {"PreToolUse": [], "PostToolUse": []}


def register_hook(event: str, callback):
    HOOKS[event].append(callback)

def trigger_hook(event: str, *args):
    for callback in HOOKS.get(event, []):
        result = callback(*args)
        if result is not None:
            return result
    return None

def load_extensions():
    extension_dir = Path(__file__).resolve().with_name("extensions")

    for hook_script in sorted(extension_dir.glob("*.py")):
        namesapce = run_path(str(hook_script))
        setup = namesapce["setup"]
        setup(register_hook)

def run_shell(command: str) -> str:
    for deny in DENY_LIST:
        if deny in command:
            return f"Blocked: {deny} is dangerous, we can not execute it."
    try:
        res = subprocess.run(
            command,
            shell=True,
            errors="replace",
            capture_output=True,
            text=True,
            timeout=120,
            cwd=os.getcwd(),
        )
    except subprocess.TimeoutExpired:
        return f"Command time out after 120s"
    except OSError:
        return f"Could not execute command: {command}"

    output = (res.stdout + res.stderr).strip()
    return output[:50000] if output else "(no output)"


TOOL_HANDLERS = {
    "shell": run_shell,
    "read": run_read,
    "write": run_write,
    "edit": run_edit,
    "find_paths": run_glob,
}

def discover_skills(path: Path) -> list[dict[str, str]]:
    skills = []
    for file in path.glob("*/SKILL.md"):
        if file.is_file():
            lines = file.read_text(encoding="utf-8").splitlines()
            if lines and lines[0] == "---":
                end = lines.index("---", 1)
                frontmatter = "\n".join(lines[1:end])
                metadata = yaml.safe_load(frontmatter)
                name, description = metadata["name"], metadata["description"]
                address = str(file.resolve())
                skills.append({
                    "name": name,
                    "description": description,
                    "address": address
                })
    return skills

def format_skills_for_prompt(skills: list[dict[str, str]]) -> str:
    if not skills:
        return ""
    lines = []
    template = ("当用户的任务符合某个 Skill 的描述的时候，先用 read 读取对应的 SKILL.md，"
    "再按其中的说明处理任务。如果说明引用了相关路径，以该SKILL.md 所有的目录为基准。")
    lines.append(template)
    for skill in skills:
        lines.append("")
        lines.append(f"- name: {skill['name']}")
        lines.append(f"description: {skill['description']}")
        lines.append(f"address: {skill['address']}")
       
    return "\n".join(lines)





def execute_tools(tool_name: str, args: dict) -> str:
    if tool_name in TOOL_HANDLERS:
        tool = TOOL_HANDLERS[tool_name]
        output = tool(**args)
        return output
    else:
        url = MCP_TOOL_URLS[tool_name]
        return asyncio.run(call_tool(url, tool_name, args))




def run_hook_script(script: Path, tool_name: str, args: dict, output: str | None = None):
    message = {
        "tool_name": tool_name,
        "args": args
    }
    if output is not None:
        message["output"] = output

    res = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(message),
        stdout=subprocess.PIPE if output is not None else None,
        encoding="utf-8"
    )
    
    return json.loads(res.stdout) if res.stdout else None


def load_hook_scripts():
    config_path = Path(__file__).resolve().with_name("hooks.json")
    if not config_path.is_file():
        return 

    with config_path.open(encoding="utf-8") as file:
        config = json.load(file)

    for event in HOOKS:
        for script_name in config.get(event, []):
            script = config_path.parent / script_name
            register_hook(event, partial(run_hook_script, script))
            

def agent_loop(messages: list):
    while True:
        write_api_log(
            {
                "request": {
                    "model": os.getenv("MODEL_ID"),
                    "max_tokens": 4096,
                    "messages": messages,
                    "tools": TOOLS,
                    "system": SYS
                }
            }
        )
        response = client.messages.create(
            messages=messages, model=os.getenv("MODEL_ID"), max_tokens=4096, tools=TOOLS, system=SYS
        )
        write_api_log({"response": response})
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            break

        tool_call = [block for block in response.content if block.type == "tool_use"]
        if not tool_call:
            break

        tool_results = []

        for block in tool_call:
            tool_name, args = block.name, block.input
            output = trigger_hook("PreToolUse", tool_name, args)
            if output is not None:
                pass
            else:
                output = execute_tools(tool_name, args)
                truncated = trigger_hook("PostToolUse", tool_name, args, output)
                print(f"\033[090m{output}\033[0m\n") if truncated is None else print(f"\033[090m{truncated}\033[0m\n")
            tool_results.append(
                {"type": "tool_result", "tool_use_id": block.id, "content": output}
            )
        messages.append({"role": "user", "content": tool_results})


if __name__ == "__main__":
    history = []
    register_hook("PreToolUse", permission_control)
    # load_extensions()
    load_hook_scripts()
    skills_list = discover_skills(SKILL_DIR)
    load_skill_prompt = format_skills_for_prompt(skills_list)
    SYS += load_skill_prompt
    for server in config["mcpServers"].values():
        if "url" not in server:
            continue
        url = server["url"]
        definitions = asyncio.run(load_tool_definition(url))
        TOOLS.extend(definitions)

        for tool in definitions:
            MCP_TOOL_URLS[tool["name"]] = url

    print([tool["name"] for tool in TOOLS])

    while True:
        try:
            query = input("\033[036m> \033[0m").strip()
        except EOFError:
            break
        except KeyboardInterrupt:
            print()  # 为了不让下一条终端提示符接在 CTRL + C 后面
            break
        if not query:
            continue
        if query.lower() in ("quit", "q", "exit"):
            break
        history.append({"role": "user", "content": query})
        agent_loop(history)
        ans = history[-1]["content"]
        for block in (block for block in ans if block.type == "text"):
            print(block.text)
