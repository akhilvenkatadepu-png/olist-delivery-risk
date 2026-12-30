"""Configure only the image copy. Keep the local Stage 10 client intact."""
from pathlib import Path


def transform(text: str) -> str:
    substitutions = {
        'BASE = f"http://127.0.0.1:{PORT}"':
        'HOST = os.environ["OLIST_API_HOST"]\n'
        'PUBLIC_PORT = int(os.environ["OLIST_API_PUBLIC_PORT"])\n'
        'BASE = f"http://127.0.0.1:{PUBLIC_PORT}"',
        'HTTPConnection("127.0.0.1", PORT, timeout=5)': 'HTTPConnection(HOST, PORT, timeout=5)',
    }
    for old, new in substitutions.items():
        if text.count(old) != 1:
            raise ValueError("Stage 10 client changed. Review its network settings before building.")
        text = text.replace(old, new)
    compile(text, 'evidence_client.py', 'exec')
    return text


if __name__ == "__main__":
    client = Path(__file__).resolve().parent / "dashboard/stage10/evidence_client.py"
    client.write_text(transform(client.read_text(encoding="utf-8")), encoding="utf-8")
