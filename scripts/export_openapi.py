"""Write docs/openapi.json from the code."""

import json
from pathlib import Path

from credit_requests.app import create_app
from credit_requests.config import Settings

app = create_app(Settings(database_url="postgresql+psycopg://", jwt_secret="x" * 32))
target = Path(__file__).parents[1] / "docs" / "openapi.json"
target.write_text(json.dumps(app.openapi(), indent=2) + "\n", "utf-8", newline="\n")
