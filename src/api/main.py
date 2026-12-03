"""API HTTP MaintiDoc avec contrôle d'accès serveur.

Les groupes ne sont jamais acceptés depuis les paramètres ou en-têtes du client.
L'identité est résolue à partir d'un jeton Bearer configuré côté serveur.
"""
from __future__ import annotations

import mimetypes
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

import fitz
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.responses import Response

from src.acces.assets import resolve_authorized_asset
from src.acces.auth import get_user_context_from_token
from src.acces.permissions import UserContext, require_payload_access


app = FastAPI(
    title="MaintiDoc API",
    version="0.2.0",
    description="API de démonstration avec filtrage documentaire par groupes.",
)
_bearer = HTTPBearer(auto_error=False)
ALLOWED_COLLECTIONS = {
    "maintidoc_text_bge_m3",
    "maintidoc_images_clip_multilingual_v1",
}
ASSET_ROOTS = (
    Path(os.getenv("MAINTIDOC_CORPUS_ROOT", "/app/corpus")),
    Path(os.getenv("MAINTIDOC_PROCESSED_ROOT", "/app/data/processed")),
)


def authenticated_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> UserContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Authentification Bearer requise",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return get_user_context_from_token(credentials.credentials)
    except (PermissionError, FileNotFoundError, ValueError) as exc:
        raise HTTPException(
            status_code=401,
            detail="Jeton invalide ou utilisateur non autorisé",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def get_qdrant_client() -> Any:
    """Construit le client Qdrant à la demande (pas de connexion à l'import)."""
    try:
        from qdrant_client import QdrantClient
    except ImportError as exc:  # pragma: no cover - dépendance définie dans requirements.txt
        raise RuntimeError("qdrant-client doit être installé") from exc
    return QdrantClient(url=os.getenv("QDRANT_URL", "http://qdrant:6333"))


def _get_authorized_payload(client: Any, collection: str, point_id: str, user: UserContext) -> dict[str, Any]:
    if collection not in ALLOWED_COLLECTIONS:
        raise HTTPException(status_code=404, detail="Collection introuvable")
    try:
        points = client.retrieve(
            collection_name=collection,
            ids=[point_id],
            with_payload=True,
            with_vectors=False,
        )
    except Exception as exc:
        # Ne pas exposer au client les détails internes de Qdrant.
        raise HTTPException(status_code=503, detail="Service de recherche indisponible") from exc
    if not points:
        raise HTTPException(status_code=404, detail="Ressource introuvable")

    payload = points[0].payload or {}
    try:
        require_payload_access(user, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Accès refusé à cette ressource") from exc
    return dict(payload)


def _inline_response(content: bytes, filename: str) -> Response:
    media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    safe_name = quote(Path(filename).name, safe="")
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{safe_name}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "maintidoc-api"}


@app.get("/api/me")
def who_am_i(user: UserContext = Depends(authenticated_user)) -> dict[str, Any]:
    """Retourne uniquement l'identité et les groupes résolus côté serveur."""
    return {
        "username": user.username,
        "display_name": user.display_name,
        "groups": sorted(user.groups),
    }


@app.get("/api/assets/{collection}/{point_id}")
def get_asset(
    collection: str,
    point_id: str,
    user: UserContext = Depends(authenticated_user),
    client: Any = Depends(get_qdrant_client),
) -> Response:
    """Ouvre une image ou un PDF après vérification des groupes du payload."""
    payload = _get_authorized_payload(client, collection, point_id, user)
    try:
        path = resolve_authorized_asset(user, payload, allowed_roots=ASSET_ROOTS)
        return _inline_response(path.read_bytes(), path.name)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Accès refusé à cette ressource") from exc
    except (FileNotFoundError, OSError) as exc:
        raise HTTPException(status_code=404, detail="Fichier introuvable") from exc


@app.get("/api/pages/{collection}/{point_id}")
def get_pdf_page(
    collection: str,
    point_id: str,
    page: int | None = None,
    user: UserContext = Depends(authenticated_user),
    client: Any = Depends(get_qdrant_client),
) -> Response:
    """Rend une seule page PDF en PNG après contrôle d'accès.

    Par défaut, utilise le numéro de page stocké dans le payload Qdrant.
    Le paramètre page est un numéro de page PDF commençant à 1.
    """
    payload = _get_authorized_payload(client, collection, point_id, user)
    try:
        path = resolve_authorized_asset(user, payload, allowed_roots=ASSET_ROOTS)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Accès refusé à cette ressource") from exc
    except (FileNotFoundError, OSError) as exc:
        raise HTTPException(status_code=404, detail="Fichier introuvable") from exc

    if path.suffix.lower() != ".pdf":
        raise HTTPException(status_code=415, detail="La ressource n'est pas un PDF")
    page_number = page if page is not None else payload.get("page")
    if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
        raise HTTPException(status_code=400, detail="Numéro de page invalide")

    try:
        with fitz.open(path) as document:
            if page_number > document.page_count:
                raise HTTPException(status_code=404, detail="Page introuvable")
            pixmap = document.load_page(page_number - 1).get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            png_bytes = pixmap.tobytes("png")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Impossible de lire cette page PDF") from exc

    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )

# ---------------------------------------------------------------------------
# Authenticated retrieval endpoint (L2)
# ---------------------------------------------------------------------------
from functools import lru_cache
from io import BytesIO
from typing import Literal
import tempfile

from fastapi import File, Form, UploadFile
from PIL import Image, UnidentifiedImageError

MAX_QUERY_IMAGE_BYTES = 10 * 1024 * 1024
ALLOWED_QUERY_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp"}


@lru_cache(maxsize=1)
def get_search_engine() -> Any:
    """Create the existing retrieval orchestrator lazily, once per API process."""
    from src.recherche.multimodal_search import MultimodalSearch

    return MultimodalSearch()


def _public_search_result(result: dict[str, Any]) -> dict[str, Any] | None:
    """Return UI-safe metadata without leaking internal absolute file paths."""
    payload = result.get("payload") or {}
    if not isinstance(payload, dict):
        return None
    record_type = payload.get("record_type")
    preview_kind = None
    if record_type in {"original_photo", "parsed_pdf_image"}:
        preview_kind = "asset"
    elif record_type == "text_chunk" and isinstance(payload.get("page"), int):
        preview_kind = "page"

    excerpt = payload.get("contenu")
    if not isinstance(excerpt, str):
        excerpt = payload.get("label") if isinstance(payload.get("label"), str) else ""

    safe_payload = {
        key: payload.get(key)
        for key in (
            "document_id", "titre", "version", "famille", "equipement_id",
            "type_document", "page", "type_element", "element_id", "record_type",
            "filename", "category",
        )
        if payload.get(key) is not None
    }
    return {
        "result_id": result.get("result_id"),
        "point_id": result.get("point_id"),
        "collection": result.get("collection"),
        "rank": result.get("rank"),
        "rrf_score": result.get("rrf_score"),
        "sources": result.get("sources", []),
        "vector_scores": result.get("vector_scores", {}),
        "preview_kind": preview_kind,
        "excerpt": excerpt[:2400],
        "payload": safe_payload,
    }


@app.post("/api/search")
def search_documents(
    query: str | None = Form(default=None),
    mode: Literal["text-only", "multimodal"] = Form(default="multimodal"),
    limit: int = Form(default=5, ge=1, le=5),
    image: UploadFile | None = File(default=None),
    user: UserContext = Depends(authenticated_user),
    engine: Any = Depends(get_search_engine),
) -> dict[str, Any]:
    """Search using the groups resolved from the authenticated Bearer token.

    The client cannot submit or override allowed_groups. Uploaded query images
    are size-limited, MIME-checked, decoded, temporarily stored and removed.
    """
    clean_query = str(query or "").strip()
    if mode == "text-only" and not clean_query:
        raise HTTPException(status_code=422, detail="Une requête textuelle est obligatoire")
    if mode == "text-only" and image is not None:
        raise HTTPException(status_code=422, detail="Le mode text-only n'accepte pas d'image")
    if mode == "multimodal" and not clean_query and image is None:
        raise HTTPException(status_code=422, detail="Fournir une question, une image ou les deux")

    temporary_path: str | None = None
    try:
        if image is not None:
            if image.content_type not in ALLOWED_QUERY_IMAGE_TYPES:
                raise HTTPException(status_code=415, detail="Format d'image non pris en charge")
            image_bytes = image.file.read(MAX_QUERY_IMAGE_BYTES + 1)
            if not image_bytes or len(image_bytes) > MAX_QUERY_IMAGE_BYTES:
                raise HTTPException(status_code=413, detail="Image vide ou supérieure à 10 Mo")
            try:
                with Image.open(BytesIO(image_bytes)) as decoded:
                    decoded.verify()
            except (UnidentifiedImageError, OSError, ValueError) as exc:
                raise HTTPException(status_code=415, detail="Fichier image invalide") from exc

            suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}[image.content_type]
            with tempfile.NamedTemporaryFile(prefix="maintidoc-query-", suffix=suffix, delete=False) as temp:
                temp.write(image_bytes)
                temporary_path = temp.name

        allowed_groups = sorted(user.groups)
        if mode == "text-only":
            results = engine.search_text_only(
                clean_query,
                allowed_groups=allowed_groups,
                limit=limit,
            )
        else:
            results = engine.search_multimodal(
                clean_query or None,
                image_path=temporary_path,
                allowed_groups=allowed_groups,
                limit=limit,
            )

        public_results: list[dict[str, Any]] = []
        for result in results:
            payload = result.get("payload") or {}
            try:
                require_payload_access(user, payload)
            except PermissionError:
                # Fail closed even if an upstream retriever ever returns a bad point.
                continue
            safe_result = _public_search_result(result)
            if safe_result is not None:
                public_results.append(safe_result)

        return {
            "mode": mode,
            "count": len(public_results),
            "groups": sorted(user.groups),
            "results": public_results,
        }
    except HTTPException:
        raise
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        # Details may contain internal paths/model diagnostics; keep them server-side.
        raise HTTPException(status_code=503, detail="Service de recherche indisponible") from exc
    finally:
        if temporary_path:
            try:
                Path(temporary_path).unlink(missing_ok=True)
            except OSError:
                pass
        if image is not None:
            try:
                image.file.close()
            except OSError:
                pass
