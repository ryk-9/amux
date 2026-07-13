# Model Context Protocol (MCP): Technical Overview

## Introduction

Model Context Protocol (MCP) is an open-source standard that provides a unified interface for connecting AI applications to external systems. Analogous to USB-C for electronic devices, MCP standardizes how AI applications like Claude and ChatGPT connect to data sources, tools, and workflows—eliminating the need for custom integrations.

## Architecture

MCP operates on a three-tier participant model:

- **MCP Host**: The AI application coordinating connections (e.g., Claude Desktop, VS Code)
- **MCP Client**: Maintains connections to servers and retrieves context for the host
- **MCP Server**: A program that exposes tools, resources, and prompts to clients

The protocol is built on two primary layers: a **transport layer** for connection management and a **data layer** implementing JSON-RPC 2.0 for message exchange.

## Transport Layer: STDIO and Streamable HTTP

MCP supports two transport mechanisms:

### STDIO Transport
For local servers, STDIO provides optimal performance by communicating over standard input/output streams. The client spawns the server as a subprocess, exchanging newline-delimited JSON-RPC messages with zero network overhead.

### Streamable HTTP with Server-Sent Events (SSE)
For remote communication, MCP uses HTTP-based transport with SSE streaming capabilities. The server exposes a single HTTP endpoint supporting POST for client-to-server messages and optional SSE streams (Content-Type: `text/event-stream`) for server-to-client communication.

**SSE enables critical real-time features:**
- Streaming multiple messages to clients during long-running operations
- Server-initiated notifications and progress reporting
- Resumable connections via event IDs and the `Last-Event-ID` header for reconnection
- Concurrent SSE stream support (with single-stream message routing)

Authentication follows standard HTTP patterns, with OAuth recommended for token acquisition.

## Tool Primitives and Registration

MCP defines three core primitives that servers expose to clients:

### Tools
Model-controlled functions that LLMs can discover and invoke autonomously. Tools interact with external systems—querying databases, calling APIs, or performing computations. Each tool declares a JSON Schema for input/output validation.

### Resources
Application-controlled, read-only data sources identified by URIs (e.g., `file:///project/src/main.rs`). Resources provide contextual information like file contents or database schemas.

### Tool Registration Flow
1. Client sends `tools/list` request
2. Server responds with tool definitions including names, descriptions, and schemas
3. Client/LLM invokes tools via `tools/call` requests

Servers declare capabilities during initialization and can emit `notifications/tools/list_changed` when available tools change, enabling dynamic tool discovery.

## Conclusion

MCP's standardized transport layer and tool registration mechanisms provide a robust foundation for AI-system integration, reducing development complexity while enabling extensible, real-time AI capabilities.

---
*Source: [Model Context Protocol Official Documentation](https://modelcontextprotocol.io/)*
