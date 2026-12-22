from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.database import Base, engine, run_safe_migrations
from app.routers import auth_onedrive, candidates, files
from cloud_storage import (
    InvalidFileError,
    StorageAuthError,
    StorageNetworkError,
    StorageNotFoundError,
    StorageQuotaError,
    StorageRateLimitError,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    run_safe_migrations(engine)
    yield


app = FastAPI(title="Cloud File Storage PoC", version="0.2.0", lifespan=lifespan)

_origins = [o.strip().rstrip("/") for o in get_settings().cors_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@app.exception_handler(InvalidFileError)
async def invalid_file_handler(_request: Request, exc: InvalidFileError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(StorageAuthError)
async def storage_auth_handler(_request: Request, exc: StorageAuthError) -> JSONResponse:
    return JSONResponse(status_code=401, content={"detail": str(exc)})


@app.exception_handler(StorageNotFoundError)
async def storage_not_found_handler(_request: Request, exc: StorageNotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(StorageRateLimitError)
async def storage_rate_limit_handler(_request: Request, exc: StorageRateLimitError) -> JSONResponse:
    return JSONResponse(status_code=429, content={"detail": str(exc)})


@app.exception_handler(StorageQuotaError)
async def storage_quota_handler(_request: Request, exc: StorageQuotaError) -> JSONResponse:
    return JSONResponse(status_code=507, content={"detail": str(exc)})


@app.exception_handler(StorageNetworkError)
async def storage_network_handler(_request: Request, exc: StorageNetworkError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(exc)})


app.include_router(auth_onedrive.router)
app.include_router(candidates.router)
app.include_router(files.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
