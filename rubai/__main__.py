"""Entry point: python -m rubai"""

import uvicorn

from .config import settings


def main() -> None:
    url = f"http://localhost:{settings.port}"
    print(f"\n  R.U.B.A.I is starting on {url}  (Ctrl+C to stop)\n")
    if not settings.api_key_present:
        print("  Warning: ANTHROPIC_API_KEY is not set (see .env.example).\n")
    uvicorn.run("rubai.server:app", host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
