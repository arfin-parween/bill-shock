from fastapi import Depends, FastAPI

from auth import current_user

app = FastAPI()


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/me")
def me(user=Depends(current_user)):
    return {"id": user.id, "plan": user.plan}
