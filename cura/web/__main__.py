"""python -m cura.web: start the nurse dashboard.

HOST and PORT default to 127.0.0.1:8000 for local use. A hosted deployment sets them
(for example HOST=0.0.0.0 PORT=7860) or runs the app with gunicorn instead.
"""
import os

from cura.web import create_app

app = create_app()
app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")), debug=False)
