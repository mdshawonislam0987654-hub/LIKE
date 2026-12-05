from datetime import datetime, timezone
import json
import time
import asyncio
import httpx
import subprocess
import os

# ✅ JWT API URL (OB55)
API_URL = "https://shawon-jwt-ob55.vercel.app/token"
MAX_RETRIES = 2
RETRY_DELAY = 60
BATCH_SIZE = 30
OUTPUT_FILE = "tokens.json"
META_FILE = "tokens_meta.json"


async def generate_single_token(client, uid: str, password: str):
    try:
        url = f"{API_URL}?uid={uid}&password={password}"
        resp = await client.get(url, timeout=30)
        if resp.status_code == 200:
            return resp.json()
        return None
    except Exception as e:
        print(f"Error for UID {uid}: {e}")
        return None


async def process_account_with_retry(client, account, index):
    uid = account["uid"]
    password = account["password"]
    for attempt in range(MAX_RETRIES):
        token_data = await generate_single_token(client, uid, password)
        tok = str(token_data.get("token") or "").strip() if isinstance(token_data, dict) else ""
        if tok:
            return {"status": "success", "account": account, "token": tok, "index": index}
        if attempt < MAX_RETRIES - 1:
            print(f"UID #{index + 1} {uid} - Empty/Failed. Retrying in {RETRY_DELAY}s...")
            await asyncio.sleep(RETRY_DELAY)
    return {"status": "failed", "account": account, "index": index}


async def main():
    input_file = "accounts.json"
    if not os.path.exists(input_file):
        print(f"⚠️ '{input_file}' not found! Creating empty file...")
        with open(input_file, "w") as f:
            json.dump([], f)
    try:
        with open(input_file) as f:
            accounts = json.load(f)
    except json.JSONDecodeError:
        print(f"Error: '{input_file}' is not valid JSON.")
        return

    print(f"🚀 Starting JWT token generation for {len(accounts)} accounts...")
    start_time = time.time()
    tokens = []
    failed_accounts = []

    if accounts:
        async with httpx.AsyncClient() as client:
            all_responses = []
            for i in range(0, len(accounts), BATCH_SIZE):
                batch = accounts[i : i + BATCH_SIZE]
                print(f"\n🔄 Processing batch: {i + 1} to {i + len(batch)}...")
                tasks = [process_account_with_retry(client, acc, i + j) for j, acc in enumerate(batch)]
                all_responses.extend(await asyncio.gather(*tasks))
                if i + BATCH_SIZE < len(accounts):
                    await asyncio.sleep(0.5)

            for res in all_responses:
                acc = res["account"]
                if res["status"] == "success":
                    tokens.append({"uid": acc["uid"], "token": res["token"]})
                    print(f"✅ UID #{res['index'] + 1} {acc['uid']} - Valid JWT generated")
                else:
                    failed_accounts.append(acc["uid"])
                    print(f"❌ UID #{res['index'] + 1} {acc['uid']} - Failed/Empty")

    if tokens:
        with open(OUTPUT_FILE, "w") as f:
            json.dump(tokens, f, indent=2)
        with open(META_FILE, "w") as f:
            json.dump({
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "total_accounts": len(accounts),
                "valid_tokens": len(tokens),
                "failed": len(failed_accounts),
            }, f, indent=2)
        print(f"💾 {len(tokens)} valid JWT tokens saved in {OUTPUT_FILE}.")
        try:
            subprocess.run(["git", "add", OUTPUT_FILE, META_FILE], check=True)
            print(f"✅ {OUTPUT_FILE} & {META_FILE} staged for Git.")
        except Exception as e:
            print(f"⚠️ Git add skipped: {e}")
    else:
        print("⚠️ 0 valid tokens generated; keeping existing tokens.json untouched.")

    total_time = time.time() - start_time
    print("\n" + "=" * 40)
    print(f"⏱️ Total time: {total_time:.2f}s")
    print(f"📦 Total accounts: {len(accounts)}")
    print(f"✔️ Valid JWT tokens: {len(tokens)}")
    print(f"❌ Failed/Empty: {len(failed_accounts)}")
    print("=" * 40)


if __name__ == "__main__":
    asyncio.run(main())
