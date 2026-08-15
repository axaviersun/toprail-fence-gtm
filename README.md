# TopRail FenceGTM

An autonomous, self-improving sales engine for residential fencing businesses. 
Designed to run as a "zero-employee" operation, handling the end-to-end funnel from lead capture to quote, with a human "Go/No-Go" gate at the final approval step.

## 🏗 Architecture

The system is split into two primary agents sharing a durable SQLite state:

1.  **LeadGen Agent**: Monitors external sources (webpages, listing sites). It uses a hybrid LLM + Regex approach to extract structured lead data (Name, Phone, Material, Budget) and injects them into the system.
2.  **GTM (Go-To-Market) Agent**: Manages the sales lifecycle:
    *   **Qualify**: Uses voice-style scripts to verify needs.
    *   **Survey**: Analyzes site photos (via LLM) to determine terrain difficulty.
    *   **Quote**: Generates cost estimates based on material/terrain and drafts narratives focused on **Cost, Warranty, and Reliability**.
    *   **Close**: Manages the final outreach.

### The "Approval Loop"
To ensure high quality and prevent AI hallucinations in pricing, the agent operates in a **Propose-Approve** cycle:
`Agent Proposes Action` $\rightarrow$ `Human Approves/Edits/Rejects` $\rightarrow$ `Agent Executes`.

## 🧠 Learning & Behavior (The Playbook)

TopRail doesn't just execute; it learns. Every human rejection or edit is treated as a training signal:

*   **Directives**: If a human says *"Too pushy, move this segment to phone and lead with value"*, the agent saves a `Directive` for that customer segment.
*   **Statistical Guardrails**: The agent tracks success/failure rates by **Channel** (Email, SMS, Phone) and **Angle** (Cost, Warranty, Reliability). 
*   **Autopilot**: Once a specific channel/angle combination hits a success threshold (e.g., 80% over 5 samples), the agent can automatically switch to `AUTOPILOT` for that segment, bypassing human approval for low-risk actions.

## 🛠 Tech Stack

*   **Core**: Python 3.9+
*   **API**: FastAPI + Uvicorn
*   **State**: SQLite (WAL mode) with Polars for metric aggregation.
*   **Frontend**: Minimalist, mobile-first HTML/JS dashboard (zero dependencies).
*   **LLM**: Plug-and-play integration via `llm.py` (supports OpenAI, Anthropic, and local models via LM Studio).

## 🚀 Quick Start

1.  **Start Server**:
    ```bash
    python3 run_server.py
    ```
2.  **Access Dashboard**: Open `http://127.0.0.1:8000` in your browser.
3.  **Verify Installation**:
    ```bash
    python3 http_check.py
    ```

## 🛡 Guardrails

*   **Sourcing**: Regex fallback ensures lead capture works even if the LLM is offline.
*   **Execution**: Critical actions (`contract`, `deposit`) are permanently gated and always require human approval.
*   **Memory**: All conversations, site photos, and quote narratives are persisted in SQLite for perfect recall across sessions.
