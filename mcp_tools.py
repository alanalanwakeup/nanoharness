import json
import asyncio
from mcp import Client

with open("mcp.json", encoding="utf-8-sig") as file:
    config = json.load(file)

async def show_tools(url):
    async with Client(url) as client:
        result = await client.list_tools()
        for tool in result.tools:
            print(tool.name)

async def call_tool(url, name, arguments):
    async with Client(url) as client:
        result = await client.call_tool(name, arguments)

    texts = []
    for block in result.content:
        if block.type == "text":
            texts.append(block.text)
    return "\n".join(texts)


async def load_tool_definition(url):
    async with Client(url) as client:
        result = await client.list_tools()

        definitions = []
        for tool in result.tools:
            definitions.append({
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.input_schema
            })

        return definitions

async def load_http_tools(servers):
    tools = []

    for server in servers.values():
        if "url" in server:
            definition = await load_tool_definition(server["url"])
            tools.extend(definition)
    return tools

if __name__ == "__main__":
    tools = asyncio.run(load_http_tools(config["mcpServers"]))
    for tool in tools:
        print(tool["name"])
