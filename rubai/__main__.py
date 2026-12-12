"""Lancement : python -m rubai"""

import uvicorn

from .config import settings


def main() -> None:
    url = f"http://localhost:{settings.port}"
    print(f"\n  R.U.B.A.I démarre sur {url}  (Ctrl+C pour arrêter)\n")
    if not settings.api_key_present:
        print(
            "  Attention : ANTHROPIC_API_KEY n'est pas définie (voir .env.example).\n"
        )
    uvicorn.run("rubai.server:app", host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
