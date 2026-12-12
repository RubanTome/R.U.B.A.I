"""Entry point: python -m rubai"""

import uvicorn

from .config import settings
from .providers import PROVIDERS, startup_provider


def main() -> None:
    url = f"http://localhost:{settings.port}"
    print(f"\n  R.U.B.A.I is starting on {url}  (Ctrl+C to stop)\n")
    print(
        f"  Brain: {PROVIDERS[startup_provider()].label} (can be changed in the app)\n"
    )
    uvicorn.run("rubai.server:app", host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
