from fastapi import FastAPI
from app.api.auth import router as auth_router
from app.api.sanitize import router as sanitize_router


app = FastAPI(title="VaultSim API")
app.include_router(sanitize_router)

app.include_router(auth_router)

@app.get("/")
def root():
    return {"status": "API running"}
