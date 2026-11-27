import os
import webbrowser

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("JOBPILOT_PORT", "8765"))
    if os.environ.get("JOBPILOT_NO_BROWSER") != "1":
        webbrowser.open(f"http://127.0.0.1:{port}")
    uvicorn.run("jobpilot.main:app", host="127.0.0.1", port=port, log_level="info")
