"""API platform request contracts; entry-point aliases remain compatible."""
from pydantic import BaseModel


class ApiProviderPayload(BaseModel):
    id: str = ""
    name: str = ""
    base_url: str = ""
    protocol: str = "openai"
    api_key: str | None = None
    rh_free_key: str | None = None
    rh_wallet_key: str | None = None
    volc_ak: str | None = None
    volc_sk: str | None = None
    volc_project_name: str = ""
    volc_region: str = ""
    image_models: list[str] = []
    chat_models: list[str] = []
    video_models: list[str] = []
    model_labels: dict[str, str] = {}
    primary: bool = False
    enabled: bool = True

class TestConnectionPayload(BaseModel):
    base_url: str = ""
    api_key: str = ""
    provider_id: str = ""

