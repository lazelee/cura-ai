"""python -m cura.web — start the nurse dashboard."""
from cura.web import create_app

app = create_app()
app.run(host="127.0.0.1", port=8000, debug=False)
