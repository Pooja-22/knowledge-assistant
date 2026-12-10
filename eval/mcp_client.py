"""Call the MCP tools with a real MCP client, the way Claude does.

  python -m eval.mcp_client general_key_5Hj4cY7bD2
  python -m eval.mcp_client finance_key_3Rt8wK1zN6 --mode legacy
"""

import argparse
import asyncio
import json

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


def show(title: str, result) -> None:
    text = result.content[0].text if result.content else ""
    try:
        data = json.loads(text)
        # Shorten long section text so the output stays readable; every other field is shown in full.
        for item in [data, *data.get("results", [])] if isinstance(data, dict) else []:
            if len(item.get("text", "")) > 110:
                item["text"] = item["text"][:110] + "…"
        text = json.dumps(data, indent=2, ensure_ascii=False)
    except ValueError:
        pass
    print(f"\n## {title}{'  [isError]' if result.is_error else ''}\n{text}")


async def main(key: str, url: str, mode: str) -> None:
    http = httpx2.AsyncClient(headers={"X-API-Key": key}, timeout=60)
    async with Client(streamable_http_client(url, http_client=http), mode=mode) as client:
        tools = await client.list_tools()
        print("Tools:", ", ".join(t.name for t in tools.tools))
        sources = await client.call_tool("list_sources", {})
        print("\n## list_sources\n" + "\n".join(
            f"- {s['title']} v{s['version']} ({s['team']})" for s in json.loads(sources.content[0].text)["sources"]))
        show('search_knowledge("salary bands")', await client.call_tool("search_knowledge", {"query": "salary bands"}))
        show('search_knowledge("lost laptop", limit=2)',
             await client.call_tool("search_knowledge", {"query": "lost laptop", "limit": 2}))
        show("get_document_section(hr-salary-bands, band-structure)",
             await client.call_tool("get_document_section", {"doc_id": "hr-salary-bands", "section_id": "band-structure"}))
        show("get_document_section(made-up-doc, made-up-section)",
             await client.call_tool("get_document_section", {"doc_id": "made-up-doc", "section_id": "made-up-section"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("key")
    parser.add_argument("--url", default="http://localhost:8080/mcp")
    parser.add_argument("--mode", default="auto", help="auto or legacy (handshake-era protocol)")
    args = parser.parse_args()
    asyncio.run(main(args.key, args.url, args.mode))
