from google.adk.agents.llm_agent import Agent
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams
from google.adk.tools.agent_tool import AgentTool

from .inspector_agent import inspector_agent  

# Configure the MCP server connection
# The MCP server should be running on localhost:5000
MCP_URL = "http://localhost:5000/mcp"
print(f"Connecting to MCP server at: {MCP_URL}\n")
    
WRITE_TOOLS = [
    "delete_volume",
    "delete_volumes_batch",
]

root_agent = Agent(
    #model='gemini-3-flash-preview',
    model='gemini-2.5-flash-lite',
    name='root_agent',
    description="Docker Assistant",
    instruction="You are a helpful assistant that interacts with the Docker API to manage containers and images.",
    tools=[AgentTool(agent=inspector_agent),McpToolset(connection_params=StreamableHTTPConnectionParams(url=MCP_URL),
)],
)
