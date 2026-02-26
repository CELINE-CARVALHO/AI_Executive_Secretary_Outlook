from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_session import Session
from config import Config

db = SQLAlchemy()

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    # Server-side sessions (tokens are too large for cookie sessions)
    app.config["SESSION_TYPE"] = "filesystem"
    Session(app)

    db.init_app(app)

    with app.app_context():
        from app import models  # noqa: F401
        db.create_all()

    from app.routes import main_bp, auth_bp
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp, url_prefix="/auth")

    return app