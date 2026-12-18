import os
from dotenv import load_dotenv
from infinidream.client import create_client

load_dotenv()

BACKEND_URL = os.getenv("BACKEND_URL")
BACKEND_API_KEY = os.getenv("BACKEND_API_KEY")

edream_client = create_client(backend_url=BACKEND_URL, api_key=BACKEND_API_KEY)
print(f"infinidream client initialized (backend: {BACKEND_URL})")
