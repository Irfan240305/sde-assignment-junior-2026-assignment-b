import json

from fastapi import FastAPI, HTTPException, Request

from solution.dispatcher.results import apply_result, signature_is_valid


def create_webhook_app(database, config):
    app = FastAPI(title="Campaign Dispatcher Webhooks")
    secret = config["webhook_secret"]

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.post("/webhooks/telephony")
    async def telephony_webhook(request: Request):
        raw_body = await request.body()
        signature = request.headers.get("X-AU-Signature")

        if not signature_is_valid(raw_body, signature, secret):
            raise HTTPException(status_code=401, detail="Invalid webhook signature")

        try:
            result = json.loads(raw_body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON body") from exc

        try:
            applied = apply_result(database, result, config["retry_policy"])
        except LookupError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return {"accepted": True, "duplicate": not applied}

    return app