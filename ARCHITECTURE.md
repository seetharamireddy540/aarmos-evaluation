# System Architecture Document

## Overview

This project implements a microservices-based architecture featuring a central policy-enforcing proxy that governs all inter-service communication. The system includes an intelligent agent capable of interacting with tools via the Model Context Protocol (MCP) and several worker services that perform specific tasks.

## High-Level Architecture

The system follows a hub-and-spoke model where all requests between services are routed through a central gateway (`service-p`). This gateway acts as a Policy Enforcement Point (PEP) and an audit logger.

### Communication Flow

1.  **Agent Workflow**: An intelligent `agent` uses a LangGraph-based workflow to interact with the `mcp-server`. All tool calls are routed through the `service-p` proxy.
2.  **Service Workflow**: An initiator service (`service-a`) triggers workflows that involve calling other services (`service-b`, `service-c`) through the `service-p` proxy.

```mermaid
graph LR
    subgraph "Intelligence Layer"
        Agent[AI Agent<br/>LangGraph + ChatOllama]
    end

    subgraph "Gateway Layer"
        ServiceP[Service P<br/>Proxy & Policy Gate]
    end

    subgraph "Tool Interface Layer"
        MCP[MCP Server<br/>FastMCP]
    end

    subgraph "Business Logic Layer"
        OrderService[Order Service<br/>FastAPI + In-Memory DB]
    end

    Agent -- "1. Tool Call (MCP Protocol)" --> ServiceP
    ServiceP -- "2. HTTP Request" --> MCP
    MCP -- "3. REST Call (via proxy)" --> ServiceP
    ServiceP -- "4. Validated Dispatch" --> OrderService
```

```mermaid
graph TD
    subgraph "Initiator"
        ServiceA[Service A<br/>FastAPI]
    end

    subgraph "Central Gateway (Hub)"
        ServiceP[Service P<br/>Policy Gate & Proxy]
    end

    subgraph "Target Workers"
        ServiceB[Service B<br/>Worker]
        ServiceC[Service C<br/>Enrichment]
    end

    ServiceA -- "Request via Proxy" --> ServiceP
    ServiceP -- "Validated Dispatch" --> ServiceB
    ServiceP -- "Validated Dispatch" --> ServiceC
```

## Component Details

### 1. Agent (`/agent`)
A LangGraph-powered agent that uses `ChatOllama` to process natural language and execute tool calls. It communicates with the MCP server via a streamable HTTP transport, proxied through `service-p`.

### 2. MCP Server (`/mcp_server`)
Provides a set of tools (e.g., `get_order_status`, `create_restock_ticket`) using the FastMCP framework. It serves as the tool provider for the agent.

### 3. Proxy & Policy Gate (`/service-p`)
The core of the system's security model. It performs several critical functions:
- **Request Routing**: Acts as a reverse proxy for all registered services.
- **Policy Enforcement**: Evaluates every incoming request against a set of predefined rules (e.g., quantity limits, allowed tags, path validation) before forwarding it to the target service.
- **Audit Logging**: Maintains an append-only, hash-chained ledger of all request decisions and outcomes.

### 4. Initiator Service (`/service-a`)
A FastAPI application that orchestrates workflows. It can initiate simple service calls or complex multi-step workflows involving multiple downstream services.

### 5. Target Worker Services (`/service-b`, `/service-c`)
- **Service B**: A worker service that handles job processing. It is configured to only accept requests that have been validated and forwarded by `service-p`.
- **Service C**: An enrichment service that adds metadata to requests based on provided tags.

## Security and Observability

### Policy Enforcement
`service-p` implements a "fail-closed" security model. Every request must match an explicit "ALLOW" rule in the `evaluate_policy` function; otherwise, it is denied. Examples of policies include:
- Restricting the `quantity` parameter in `service-b` calls.
- Validating the `tag` parameter in `service-c` calls.
- Filtering allowed MCP RPC methods.

### Audit Ledger
The `ReceiptLedger` in `service-p` creates a cryptographically linked chain of events. Each entry (receipt) contains:
- Request metadata (ID, target, path, method)
- The policy decision (ALLOW/DENY) and the reason
- The upstream status (if dispatched)
- A SHA-256 hash of the current entry, which includes the hash of the previous entry.

This ensures that the audit log is immutable and any tampering can be detected by verifying the hash chain.

## Service Registry (Ports)

| Service | Port | Description |
| :--- | :--- | :--- |
| `service-p` | 8000 | Proxy & Policy Gate |
| `service-a` | 8001 | Initiator |
| `service-b` | 8002 | Worker |
| `service-c` | 8003 | Enrichment |
| `mcp-server` | 8050 | Tool Provider |
| `order-service` | 8055 | Order REST API (accepts only proxy-forwarded calls) |
