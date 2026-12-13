import os

import requests
from dotenv import load_dotenv

load_dotenv()   # antes funcionaba solo porque gemini_adp lo llamaba primero
ACCESS_TOKEN = os.getenv("ACCESS_TOKEN")
PERSON_URN = os.getenv("URN_PERSON")
TIMEOUT = 20  # segundos
MAX_TEXT = 3000  # límite de caracteres de un post de LinkedIn


class LinkedInError(Exception):
    """Un fallo de LinkedIn, con un mensaje que dice qué hacer."""


def _detail(r):
    try:
        data = r.json()
        return str(data.get("message") or data)[:300]
    except (ValueError, AttributeError):
        return (r.text or "")[:200]


def _check(r, what, ok=(200, 201)):
    """Lanza LinkedInError con un mensaje claro si la respuesta no fue exitosa."""
    if r.status_code in ok:
        return
    if r.status_code == 401:
        raise LinkedInError(f"{what}: el token de LinkedIn venció o fue revocado (401). "
                            "Generá uno nuevo y actualizá ACCESS_TOKEN en el .env.")
    if r.status_code == 403:
        raise LinkedInError(f"{what}: sin permiso (403). El token necesita el permiso w_member_social. "
                            f"{_detail(r)}")
    if r.status_code == 429:
        raise LinkedInError(f"{what}: demasiadas solicitudes (429). Esperá un rato y reintentá.")
    raise LinkedInError(f"{what}: LinkedIn respondió {r.status_code}. {_detail(r)}")


def register_upload():
    url = "https://api.linkedin.com/v2/assets?action=registerUpload"

    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Content-Type": "application/json",
        "X-Restli-Protocol-Version": "2.0.0",
        "LinkedIn-Version": "202501"
    }

    body = {
        "registerUploadRequest": {
            "recipes": [
                "urn:li:digitalmediaRecipe:feedshare-image"
            ],
            "owner": PERSON_URN,
            "serviceRelationships": [
                {
                    "relationshipType": "OWNER",
                    "identifier": "urn:li:userGeneratedContent"
                }
            ]
        }
    }

    r = requests.post(
        url,
        headers=headers,
        json=body,
        timeout=TIMEOUT
    )
    _check(r, "Registrar la imagen")

    return r.json()


def publish_linkedin(text: str, media_paths=None):
    """Publica el post. Devuelve (status, respuesta) si LinkedIn lo creó; si no, lanza LinkedInError
    (o un error de red de requests)."""
    media_assets = []
    for path in media_paths or []:
        asset = upload_image(path)
        media_assets.append({
            "status": "READY",
            "media": asset
        })
    url = "https://api.linkedin.com/v2/ugcPosts"
    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Content-Type": "application/json",
        "X-Restli-Protocol-Version": "2.0.0"
    }
    body = {
        "author": PERSON_URN,
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": text},
                "shareMediaCategory": (
                    "IMAGE"
                    if media_assets
                    else "NONE"
                ),
                "media": media_assets
            }

        },
        "visibility": {
            "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"
        }
    }
    r = requests.post(
        url,
        headers=headers,
        json=body,
        timeout=TIMEOUT
    )
    _check(r, "Publicar el post", ok=(201,))
    return r.status_code, r.json()


def upload_image(image_path):

    upload_data = register_upload()

    try:
        upload_url = (
            upload_data["value"]
            ["uploadMechanism"]
            ["com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest"]
            ["uploadUrl"]
        )
        asset = upload_data["value"]["asset"]
    except (KeyError, TypeError):
        raise LinkedInError("Registrar la imagen: LinkedIn respondió con un formato inesperado.") from None

    with open(image_path, "rb") as f:
        image_binary = f.read()

    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}"
    }

    r = requests.put(
        upload_url,
        data=image_binary,
        headers=headers,
        timeout=TIMEOUT
    )
    _check(r, "Subir la imagen")

    return asset


def get_first_png(folder_path):
    png_files = sorted([
        f for f in os.listdir(folder_path)
        if f.lower().endswith(".png")
    ])

    if not png_files:
        return None

    return os.path.join(folder_path, png_files[0])


def post_to_linkedin(text, image_path=None):
    """Para publish.py: True solo si LinkedIn confirmó la publicación. Nunca lanza una excepción."""
    if not ACCESS_TOKEN or not PERSON_URN:
        print("    [❌] LinkedIn: faltan ACCESS_TOKEN o URN_PERSON en el .env.")
        return False
    if not text or not text.strip():
        print("    [❌] LinkedIn: el post está vacío.")
        return False
    if len(text) > MAX_TEXT:
        print(f"    [❌] LinkedIn: el post tiene {len(text)} caracteres y el máximo es {MAX_TEXT}.")
        return False
    try:
        publish_linkedin(text, [image_path] if image_path else [])
    except LinkedInError as e:
        print(f"    [❌] LinkedIn: {e}")
        return False
    except (requests.RequestException, OSError) as e:
        print(f"    [❌] LinkedIn: error de red o de archivo: {e}")
        return False
    print("    [✓] LinkedIn: post publicado" + (" con imagen." if image_path else "."))
    return True