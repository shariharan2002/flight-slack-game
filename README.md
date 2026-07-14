# Flight Slack Game

A lightweight Streamlit game that demonstrates how scheduled connection slack absorbs and redistributes delay across a six-flight rotation.

## Repository layout

```text
.
├── streamlit_app.py
├── requirements.txt
├── .streamlit/
│   └── config.toml
└── flight_timeline_component/
    ├── __init__.py
    ├── component.py
    └── frontend/
        └── index.html
```

The interactive timeline is stored inside the repository, so there is no Node.js build step, database, API key, or external service.

## Run locally

Use Python 3.10 or newer. Python 3.12 is recommended for deployment.

### Windows PowerShell

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run streamlit_app.py
```

### macOS or Linux

```bash
python3 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements.txt && python -m streamlit run streamlit_app.py
```

## Push to GitHub

Create an empty GitHub repository, open a terminal in this project folder, and run:

```bash
git init && git add . && git commit -m "Deploy Flight Slack Game" && git branch -M main && git remote add origin https://github.com/YOUR_USERNAME/flight-slack-game.git && git push -u origin main
```

Replace `YOUR_USERNAME` with your GitHub username. Do not initialize the GitHub repository with another README, `.gitignore`, or license before this first push.

You can also upload these files through GitHub's web interface using **Add file → Upload files**. Preserve the folder structure, especially `flight_timeline_component/frontend/index.html` and `.streamlit/config.toml`.

## Deploy on Streamlit Community Cloud

1. Sign in to Streamlit Community Cloud with GitHub.
2. Click **Create app** or **New app**.
3. Select the GitHub repository and the `main` branch.
4. Set the main file path to `streamlit_app.py`.
5. In advanced settings, select Python 3.12. No secrets are required.
6. Click **Deploy**.

Every push to the selected GitHub branch will update the deployed app automatically.

## Game model

For flight `i`, scheduled connection slack is

```text
slack_i = max(0, SDT_i - SAT_(i-1))
```

and propagated arrival delay is

```text
delay_1 = max(0, primary_1)
delay_i = max(0, delay_(i-1) + primary_i - slack_i)
```

The score is total arrival delay across the six flights. The optimal and worst allocation buttons solve the corresponding fixed-budget allocation exactly on a five-minute grid.
