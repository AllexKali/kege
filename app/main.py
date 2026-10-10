from fastapi import FastAPI
from app.api.files import router as files_router
from app.api.auth import router as auth_router
from app.api.users import router as users_router
from app.api.groups import router as groups_router
from app.api.assignments import router as assignments_router
from app.api.attempts import router as attempts_router
from app.api.analytics import router as analytics_router

app = FastAPI()

app = FastAPI(title="KEGE Platform API", version="1.0.0")

app.include_router(files_router)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(groups_router)
app.include_router(assignments_router)
app.include_router(attempts_router)
app.include_router(analytics_router)


@app.get("/")
async def root():
    return {"message": "Welcome to KEGE Platform API!"}


