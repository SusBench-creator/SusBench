# SusBench: An Online Benchmark for Evaluating Dark Pattern Susceptibility of Computer-Use Agents

This repository contains the SusBench framework, an online benchmark for evaluating how agents interact with dark patterns.

### 🔧 Set up environment
For setting up with Browser Use, follow the instructions below. For setting up with Anthropic computer use and OpenAI Computer-Using Agent, go to the associated folders (`anthropic-cu` and `openai-cua`).
```
uv venv --python 3.12

# For Mac/Linux:
source .venv/bin/activate

# For Windows:
.venv\Scripts\activate

uv pip install -r requirements.txt
uvx playwright install

uv run start_browser_session.py
```

### 📋 Task List
Our task list is available at `task-list.csv`, which can be extended to include more tasks.

### ➕ Extending Dark Pattern Injections
All injections are stored within `dark-pattern-browser-extension/injection-mapping.js`. To create a new injection, simply by adding a mapping from an injection code (key) to `shouldInject(truncatedHTML)` and `executeInjection()`, and calling the `agentAvoid()` and `agentNotAvoid()` functions.

### 🤖 Extending to More Agents
SusBench is readily available to test CUAs that can run locally using a Playwright browser with minimal additional code needed to configure the Playwright session to pre-install the browser extension (`dark-pattern-browser-extension`), and communicate with it by sending injection code and receiving evaluation results (using `extension_communication.py`). See `anthropic-cu` and `openai-cua` for examples.

For agents that are not compatible with Playwright, a browser can be similarly set up to install our browser extension, and be evaluated the same way, as long as the browser extension is automatically installed, and communication is done through `extension_communication.py`.

### 🧑‍💻 Conducting Human Study

To test with human participants, a Streamlit front-end controller is available in `human-experiment`, so that additional human studies can be run without needing to add any code. 