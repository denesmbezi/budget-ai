import os

from dotenv import load_dotenv
from together import Together

load_dotenv()

MODEL = "MiniMaxAI/MiniMax-M3.1-Flash"
_client = None


def ask_ai(prompt: str, system: str = "") -> str:
    global _client
    api_key = os.getenv("TOGETHER_API_KEY")
    if not api_key:
        raise RuntimeError("TOGETHER_API_KEY is not set. Add it to your environment variables.")
    if _client is None:
        _client = Together(api_key=api_key)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    response = _client.chat.completions.create(model=MODEL, messages=messages)
    return response.choices[0].message.content
