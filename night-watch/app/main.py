"""Create the FastAPI application and register its routes."""

from fastapi import FastAPI

from app.api.routes import router

app = FastAPI(title="Night Watch")
app.include_router(router)
