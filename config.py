import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    # Flask
    SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production")
    DEBUG = os.getenv("FLASK_DEBUG", "False") == "True"

    # SQLite / SQLAlchemy
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///secretary.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Microsoft / Azure AD
    CLIENT_ID = os.getenv("CLIENT_ID")
    CLIENT_SECRET = os.getenv("CLIENT_SECRET")
    TENANT_ID = os.getenv("TENANT_ID")
    REDIRECT_URI = os.getenv("REDIRECT_URI", "http://localhost:5000/auth/callback")
    AUTHORITY = f"https://login.microsoftonline.com/{os.getenv('TENANT_ID')}"
    SCOPES = ["Mail.Read", "Mail.Send", "Calendars.ReadWrite", "User.Read"]

    # Groq
    GROQ_API_KEY = os.getenv("GROQ_API_KEY")
    GROQ_MODEL = os.getenv("GROQ_MODEL", "llama3-8b-8192")  # or mixtral-8x7b-32768
    GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"