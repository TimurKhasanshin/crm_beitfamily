import os, sys

BACKEND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend")
os.chdir(BACKEND)
sys.path.insert(0, BACKEND)

from a2wsgi import ASGIMiddleware
from main import app

application = ASGIMiddleware(app)