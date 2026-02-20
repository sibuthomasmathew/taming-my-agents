# inspector_agent.py
from google.adk.agents.llm_agent import Agent
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams

MCP_URL = "http://localhost:5000/mcp"

READ_ONLY_TOOLS = [
    "list_volumes",
    "inspect_volume",
    "get_images",
    "get_containers",
    "get_disk_usage",
    "identify_stale_volumes",
]

inspector_agent = Agent(
    model="gemini-2.5-flash-lite",
    name="inspector_agent",
    description="Analyses Docker volumes and identifies stale ones. Never deletes anything.",
    instruction="""
You are a Docker Volume Inspector. Analyse volumes and produce a staleness report.

1. Call identify_stale_volumes to get ranked candidates
2. Call get_disk_usage for total reclaimable space
3. Return a structured report with a table of volumes, confidence levels, sizes and reasons
""",
    tools=[
        McpToolset(
            connection_params=StreamableHTTPConnectionParams(url=MCP_URL),
            tool_filter=READ_ONLY_TOOLS,
        )
    ],
)
