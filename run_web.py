import sys
import os
from pathlib import Path

# Ajusta caminhos
BASE_DIR = Path(__file__).resolve().parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies"), str(BASE_DIR / "tui")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from streamlit.web import cli as stcli

if __name__ == "__main__":
    port = os.getenv("PORT", "8501")
    host = os.getenv("HOST", "0.0.0.0")
    dashboard_file = str(BASE_DIR / "web_dashboard.py")
    
    sys.argv = [
        "streamlit",
        "run",
        dashboard_file,
        f"--server.port={port}",
        f"--server.address={host}",
        "--server.headless=true",
        "--browser.gatherUsageStats=false",
        "--theme.base=dark",
    ]
    sys.exit(stcli.main())
