# Project Name

A microservices-based system featuring an intelligent agent, a central policy-enforcing proxy, and various worker services.

## Overview

This project demonstrates a secure, orchestrated communication pattern between microservices. At its heart is a central proxy that not only routes requests but also enforces fine-grained security policies and maintains a cryptographically secure audit trail.

## Key Features

- **Intelligent Agent**: A LangGraph-powered agent that interacts with tools via the Model Context Protocol (MCP).
- **Policy-Enforcing Proxy**: A central gateway (`service-p`) that implements a "fail-closed" security model, validating every request against predefined rules before dispatching it.
- **Cryptographic Audit Ledger**: An append-only, hash-chained receipt log that ensures the integrity of the system's history.
- **Microservice Ecosystem**: A collection of specialized services (`service-a` through `service-p`) demonstrating different roles such as initiators, workers, and enrichment targets.

## Architecture

For a detailed technical breakdown of the system structure, communication flows, and security mechanisms, please refer to the [ARCHITECTURE.md](./ARCHITECTURE.md) file.

## Getting Started

### Prerequisites

- Python 3.10+
- Ollama (for the local LLM)

### Running the System

1.  **Start the MCP Server**: Provides the tools for the agent.
2.  **Start the Proxy (Service P)**: The mandatory gateway for all communications.
3.  **Start the Worker Services**: (Service A, B, C, etc.)
4.  **Start the Agent**: To interact with the tools via natural language.

*(Note: Actual startup commands and configuration details depend on your specific environment setup.)*

## Security Model

The system follows a strict security-first approach:
- **Zero Trust**: No service is trusted by default. All inter-service calls must pass through the `service-p` proxy.
- **Policy Validation**: Every request is inspected for compliance with security policies (e.g., payload constraints, parameter validation).
- **Immutable Logs**: Every decision made by the proxy is recorded in a hash-chained ledger, making it impossible to alter the history without detection.

## License

[Specify License Type]
