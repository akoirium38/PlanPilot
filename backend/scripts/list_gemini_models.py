"""List the Gemini models your API key can use for text generation.

Run from backend/:  uv run python -m scripts.list_gemini_models
Then put the chosen id in backend/.env as GEMINI_MODEL (without the "models/" prefix).
"""

import sys

from google import genai

from app.config import get_settings


def main() -> None:
    key = get_settings().gemini_api_key
    if not key:
        sys.exit("GEMINI_API_KEY missing in backend/.env")
    client = genai.Client(api_key=key)
    for model in client.models.list():
        actions = model.supported_actions or []
        if "generateContent" in actions:
            name = (model.name or "").removeprefix("models/")
            print(f"{name:45} {model.display_name or ''}")


if __name__ == "__main__":
    main()
