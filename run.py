"""Run the private classroom locally with the project virtual environment."""

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "classroom.server:app", host="127.0.0.1", port=8765, proxy_headers=False, access_log=False
    )
