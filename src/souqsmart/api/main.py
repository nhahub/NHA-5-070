
from fastapi import FastAPI

from souqsmart.api.routes import router


app = FastAPI(
    title="SouqSmart API",
    description="AI Shopping and Product Comparison Assistant",
    version="1.0.0",
)

app.include_router(
    router,
    prefix="/api/v1",
    tags=["SouqSmart"],
)


@app.get("/")
def root():
    return {
        "message": "Welcome to SouqSmart API",
        "version": "1.0.0",
        "docs": "/docs",
    }
