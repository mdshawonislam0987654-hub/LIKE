```python
from __future__ import annotations
from collections import Counter
from datetime import datetime, timezone
from flask import Flask, request, jsonify
import asyncio
import binascii
import json
import os
import random
import time
import aiohttp
import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from google.protobuf.json_format import MessageToJson
from google.protobuf.message import DecodeError
import like_pb2
import like_count_pb2
import uid_generator_pb2

app = Flask(__name__)

_AES_KEY = b'Yg&tc%DEuh6%Zc^8'
_AES_IV = b'6oyZDr22E3ychjM%'
_TOKEN_CACHE: dict[str, list] = {}
_HTTP_SESSION = requests.Session()
_LAST_BATCH: dict = {"at": None, "region": None, "total_tokens": 0, "results": {}}


_BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _read_valid_tokens(filepath: str) -> list:
    try:
        with open(filepath, "r") as f:
            raw = json.load(f)
        if not isinstance(raw, list):
            return []
        return [t for t in raw if isinstance(t, dict) and str(t.get("token") or "").strip()]
    except Exception:
        return []


def _resolve_and_load():
    for name in ("tokens.json", "token_bd.json", "token_ind.json", "token_br.json"):
        fp = os.path.join(_BASE_DIR, name)
        if os.path.exists(fp):
            toks = _read_valid_tokens(fp)
            if toks:
                return name, toks
    return "tokens.json", []


def load_tokens(server_name: str = "BD"):
    if "active" in _TOKEN_CACHE and _TOKEN_CACHE["active"]:
        return _TOKEN_CACHE["active"]
    name, tokens = _resolve_and_load()
    if tokens:
        _TOKEN_CACHE["active"] = tokens
        _TOKEN_CACHE["file"] = name
        return tokens
    return None


def _token_file_info() -> dict:
    try:
        tokens = load_tokens()
        cnt = len(tokens) if isinstance(tokens, list) else 0
        filename = _TOKEN_CACHE.get("file", "tokens.json")
        updated_at = None
        meta_path = os.path.join(_BASE_DIR, "tokens_meta.json")
        if os.path.exists(meta_path):
            with open(meta_path, "r") as mf:
                updated_at = json.load(mf).get("generated_at")
        if not updated_at:
            fp = os.path.join(_BASE_DIR, filename)
            if os.path.exists(fp):
                mtime = os.path.getmtime(fp)
                if mtime > 1600000000:
                    updated_at = datetime.fromtimestamp(mtime, timezone.utc).isoformat()
        return {"file": filename, "count": cnt, "updated_at": updated_at}
    except Exception:
        return {"file": "tokens.json", "count": 0, "updated_at": None}


def encrypt_message(plaintext: bytes):
    try:
        cipher = AES.new(_AES_KEY, AES.MODE_CBC, _AES_IV)
        return binascii.hexlify(cipher.encrypt(pad(plaintext, AES.block_size))).decode("utf-8")
    except Exception as e:
        app.logger.error(f"Error encrypting message: {e}")
        return None


def create_protobuf_message(user_id, region):
    try:
        message = like_pb2.like()
        message.uid = int(user_id)
        message.region = region.upper()
        return message.SerializeToString()
    except Exception as e:
        app.logger.error(f"Error creating protobuf message: {e}")
        return None


async def send_request(session: aiohttp.ClientSession, edata: bytes, token: str, url: str, semaphore: asyncio.Semaphore):
    headers = {
        "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 9; ASUS_Z01QD Build/PI)",
        "Connection": "Keep-Alive",
        "Accept-Encoding": "gzip",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/x-www-form-urlencoded",
        "Expect": "100-continue",
        "X-Unity-Version": "2018.4.11f1",
        "X-GA": "v1 1",
        "ReleaseVersion": "OB55",
    }
    async with semaphore:
        try:
            async with session.post(url, data=edata, headers=headers) as response:
                await response.read()
                return str(response.status)
        except Exception:
            return "err"


async def send_multiple_requests(uid, server_name, url):
    protobuf_message = create_protobuf_message(uid, server_name)
    if protobuf_message is None:
        return None
    encrypted_uid = encrypt_message(protobuf_message)
    if encrypted_uid is None:
        return None

    tokens = load_tokens(server_name)
    if not tokens:
        return None

    token_list = [t["token"] for t in tokens if t.get("token")]
    if not token_list:
        return None

    random.shuffle(token_list)
    edata = bytes.fromhex(encrypted_uid)
    semaphore = asyncio.Semaphore(80)
    connector = aiohttp.TCPConnector(ssl=False, limit=80)
    timeout = aiohttp.ClientTimeout(total=10)

    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        statuses = await asyncio.gather(
            *[send_request(session, edata, token, url, semaphore) for token in token_list],
            return_exceptions=True,
        )
    counts = dict(Counter(str(s) for s in statuses))
    _LAST_BATCH["at"] = datetime.now(timezone.utc).isoformat()
    _LAST_BATCH["region"] = server_name
    _LAST_BATCH["total_tokens"] = len(token_list)
    _LAST_BATCH["results"] = counts
    return counts


def enc(uid):
    try:
        message = uid_generator_pb2.uid_generator()
        message.uid = int(uid)
        message.value = 1
        return encrypt_message(message.SerializeToString())
    except Exception as e:
        app.logger.error(f"Error creating uid protobuf: {e}")
        return None


def make_request(encrypt, server_name, token):
    try:
        if server_name == "IND":
            url = "https://client.ind.freefiremobile.com/GetPlayerPersonalShow"
        elif server_name in {"BR", "US", "SAC", "NA"}:
            url = "https://client.us.freefiremobile.com/GetPlayerPersonalShow"
        else:
            url = "https://clientbp.ppmainecoonghj.com/GetPlayerPersonalShow"
        headers = {
            "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 9; ASUS_Z01QD Build/PI)",
            "Connection": "Keep-Alive",
            "Accept-Encoding": "gzip",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Expect": "100-continue",
            "X-Unity-Version": "2018.4.11f1",
            "X-GA": "v1 1",
            "ReleaseVersion": "OB55",
        }
        response = _HTTP_SESSION.post(url, data=bytes.fromhex(encrypt), headers=headers, verify=False, timeout=15)
        items = like_count_pb2.Info()
        items.ParseFromString(response.content)
        return items
    except (DecodeError, Exception) as e:
        app.logger.error(f"Error in make_request: {e}")
        return None



def _fetch_info_multi(encrypted_uid, server_name, tokens, limit=5):
    for item in tokens[:limit]:
        tok = item.get("token")
        if not tok:
            continue
        res = make_request(encrypted_uid, server_name, tok)
        if res is not None:
            return res
    return None

@app.route("/", methods=["GET"])
@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "service": "SHAWON Vercel Like Engine",
        "jwt_tokens": _token_file_info(),
        "last_batch": _LAST_BATCH,
    }), 200


@app.route("/like", methods=["GET"])
def handle_requests():
    worker_secret = os.getenv("WORKER_SECRET", "").strip()
    if worker_secret and request.headers.get("X-Worker-Secret", "").strip() != worker_secret:
        return jsonify({"error": "Unauthorized"}), 401

    uid = request.args.get("uid")
    server_name = request.args.get("server_name", "").upper()
    if not uid or not server_name:
        return jsonify({"error": "UID and server_name are required"}), 400

    t0 = time.perf_counter()
    try:
        tokens = load_tokens(server_name)
        if not tokens:
            raise Exception("Failed to load tokens.")
        encrypted_uid = enc(uid)
        if encrypted_uid is None:
            raise Exception("Encryption of UID failed.")

        before = _fetch_info_multi(encrypted_uid, server_name, tokens)
        if before is None:
            raise Exception("Failed to retrieve initial player info.")
        data_before = json.loads(MessageToJson(before))
        before_like = int(data_before.get("AccountInfo", {}).get("Likes", 0) or 0)

        if server_name == "IND":
            url = "https://client.ind.freefiremobile.com/LikeProfile"
        elif server_name in {"BR", "US", "SAC", "NA"}:
            url = "https://client.us.freefiremobile.com/LikeProfile"
        else:
            url = "https://clientbp.ppmainecoonghj.com/LikeProfile"

        batch_counts = asyncio.run(send_multiple_requests(uid, server_name, url)) or {}

        after = _fetch_info_multi(encrypted_uid, server_name, tokens)
        if after is None:
            raise Exception("Failed to retrieve player info after like requests.")
        data_after = json.loads(MessageToJson(after))
        info = data_after.get("AccountInfo", {})
        after_like = int(info.get("Likes", 0) or 0)
        like_given = after_like - before_like

        return jsonify({
            "LikesGivenByAPI": like_given,
            "LikesbeforeCommand": before_like,
            "LikesafterCommand": after_like,
            "PlayerNickname": str(info.get("PlayerNickname", "")),
            "PlayerRegion": str(info.get("region", "")),
            "PlayerLevel": str(info.get("level", "")),
            "UID": int(info.get("UID", uid) or uid),
            "status": 1 if like_given != 0 else 2,
            "_meta": {
                "ms": int((time.perf_counter() - t0) * 1000),
                "tokens": len(tokens),
                "batch": batch_counts,
            },
        })
    except Exception as e:
        app.logger.error(f"Error processing request: {e}")
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(debug=True, use_reloader=False)
```
