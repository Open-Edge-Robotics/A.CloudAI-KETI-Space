import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import os

import uvicorn
from backend.server import create_app


if __name__ == "__main__":
    uvicorn.run(create_app(),
                host=os.environ.get("BACKEND_HOST", os.environ.get("SHOECARE_HOST", "0.0.0.0")),
                port=int(os.environ.get("SHOECARE_PORT", "8000")), workers=1)
