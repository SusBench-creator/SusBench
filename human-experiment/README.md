### Run a human study
Complete the following steps to set up an environment specifically for human experiments. Do NOT use the agent environments.
```
cd human-experiment
uv venv --python 3.12

# For Mac/Linux:
source .venv/bin/activate

# For Windows:
.venv\Scripts\activate

uv pip install -r requirements.txt
uvx playwright install
```

To start the front end, run:
```
cd ..
streamlit run human-experiment/start_exp.py
```

When switching between environments, run:
```
deactivate
```