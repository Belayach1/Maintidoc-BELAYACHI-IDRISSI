from __future__ import annotations

import os
from io import BytesIO
from typing import Any

import requests
import streamlit as st


API_BASE = os.getenv("MAINTIDOC_API_URL", "http://api:8000").rstrip("/")
REQUEST_TIMEOUT = 90

st.set_page_config(page_title="MaintiDoc", page_icon="🔧", layout="wide")
st.title("MaintiDoc — Assistant de recherche maintenance")
st.caption("Recherche documentaire textuelle et multimodale avec contrôle d'accès par groupes.")

with st.sidebar:
    st.header("Authentification")
    token = st.text_input("Jeton Bearer", type="password", help="Jeton de démonstration fourni côté serveur.")
    st.caption("Les groupes autorisés sont déterminés par le serveur à partir du jeton.")
    verify = st.button("Vérifier mon identité", disabled=not token)
    if verify:
        try:
            response = requests.get(
                f"{API_BASE}/api/me",
                headers={"Authorization": f"Bearer {token}"},
                timeout=15,
            )
            if response.ok:
                identity = response.json()
                st.success(f"Connecté : {identity['display_name']}")
                st.write("Groupes : " + ", ".join(identity["groups"]))
            else:
                st.error(f"Authentification refusée ({response.status_code}).")
        except requests.RequestException as exc:
            st.error(f"API inaccessible : {exc}")

st.subheader("Interroger la documentation")
mode_label = st.radio(
    "Mode de recherche",
    ["Recherche textuelle", "Recherche multimodale"],
    horizontal=True,
)
mode = "text-only" if mode_label == "Recherche textuelle" else "multimodal"
query = st.text_input("Question", placeholder="Ex. : Que signifie le voyant orange clignotant sur la MarkJet 450 ?")
query_image = None
if mode == "multimodal":
    query_image = st.file_uploader("Ajouter une photo (PNG, JPEG ou WEBP)", type=["png", "jpg", "jpeg", "webp"])

if st.button("Rechercher", type="primary"):
    if not token:
        st.error("Saisis d'abord ton jeton Bearer dans la barre latérale.")
    elif not query.strip() and query_image is None:
        st.warning("Saisis une question ou ajoute une image.")
    else:
        headers = {"Authorization": f"Bearer {token}"}
        data = {"mode": mode, "query": query.strip(), "limit": "5"}
        files = None
        if query_image is not None:
            files = {"image": (query_image.name, query_image.getvalue(), query_image.type or "application/octet-stream")}
        try:
            with st.spinner("Recherche dans les documents autorisés…"):
                response = requests.post(
                    f"{API_BASE}/api/search",
                    headers=headers,
                    data=data,
                    files=files,
                    timeout=REQUEST_TIMEOUT,
                )
            if response.status_code == 401:
                st.error("Jeton invalide ou absent.")
            elif response.status_code == 403:
                st.error("Accès refusé.")
            elif not response.ok:
                detail: Any = response.json().get("detail", response.text)
                st.error(f"Erreur API ({response.status_code}) : {detail}")
            else:
                body = response.json()
                st.success(f"{body['count']} résultat(s) — mode {body['mode']} — groupes : {', '.join(body['groups'])}")
                for item in body["results"]:
                    payload = item.get("payload", {})
                    title = payload.get("titre") or payload.get("document_id") or "Résultat sans titre"
                    page = payload.get("page")
                    heading = f"{item.get('rank', '?')}. {title}"
                    if page:
                        heading += f" — page {page}"
                    with st.expander(heading, expanded=(item.get("rank") == 1)):
                        metadata = [str(value) for value in (payload.get("type_document"), payload.get("version"), payload.get("equipement_id")) if value]
                        if metadata:
                            st.caption(" · ".join(metadata))
                        st.caption(
                            f"Score RRF : {item.get('rrf_score', 0):.6f} | Sources : {', '.join(item.get('sources') or [])}"
                        )
                        excerpt = item.get("excerpt") or ""
                        if excerpt:
                            st.text(excerpt[:2400])
                        preview_kind = item.get("preview_kind")
                        collection = item.get("collection")
                        point_id = item.get("point_id")
                        if preview_kind and collection and point_id:
                            if preview_kind == "page":
                                preview_url = f"{API_BASE}/api/pages/{collection}/{point_id}"
                            else:
                                preview_url = f"{API_BASE}/api/assets/{collection}/{point_id}"
                            try:
                                preview_response = requests.get(
                                    preview_url,
                                    headers=headers,
                                    timeout=30,
                                )
                                if preview_response.ok and preview_response.headers.get("content-type", "").startswith("image/"):
                                    st.image(BytesIO(preview_response.content), use_container_width=True)
                                elif not preview_response.ok:
                                    st.caption(f"Aperçu indisponible ({preview_response.status_code}).")
                            except requests.RequestException:
                                st.caption("Aperçu indisponible (API non joignable).")
        except requests.RequestException as exc:
            st.error(f"Impossible de contacter l'API : {exc}")

st.divider()
st.caption("Prototype L2 : comptes fictifs et jetons locaux. Les groupes ne sont jamais fournis par l'interface au moteur de recherche.")
