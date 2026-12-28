import os

# The shared app is constructed when test modules import wealth_api.main.
os.environ["APP_ENV"] = "local"
