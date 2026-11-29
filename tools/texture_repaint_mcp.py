"""Run the existing WebGL repaint engine for a local MCP request."""
import asyncio
import base64
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://islechain-repaint.local"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Pose(Contract):
    position: tuple[float, float, float]
    target: tuple[float, float, float] = (0, 0, 0)
    fov: float = Field(default=45, gt=0, lt=180)
    width: int | None = Field(default=None, ge=16, le=2048)
    height: int | None = Field(default=None, ge=16, le=2048)


class Layer(Contract):
    view: int = Field(ge=0)
    image: str
    mask: str | None = None
    mask_space: Literal["view", "uv"] = "view"
    invert_mask: bool = False
    opacity: float = Field(default=1, ge=0, le=1)


class RepaintRequest(Contract):
    model: str = Field(description="Absolute path to a local model.")
    destination: str = Field(description="Absolute path to a new output directory.")
    part_id: str | None = None
    batch: Literal[4, 6, 9] | None = None
    poses: list[Pose] = Field(default_factory=list, max_length=9)
    layers: list[Layer] = Field(default_factory=list, max_length=18,
                                description="Leave empty to export camera captures. Supply edited images to bake.")
    resolution: Literal[512, 1024, 2048, 4096] = 1024
    view_resolution: Literal[256, 512, 1024, 2048] = 512
    preserve_base: bool = True
    export_glb: bool = True

    @model_validator(mode="after")
    def check_views(self):
        count = (self.batch or 0) + len(self.poses)
        if not count:
            raise ValueError("Specify a batch or at least one pose.")
        if any(layer.view >= count for layer in self.layers):
            raise ValueError("Layer view is outside the capture list.")
        return self


async def repaint(arguments):
    from playwright.async_api import async_playwright

    request = RepaintRequest.model_validate(arguments)
    destination = Path(request.destination)
    if not destination.is_absolute() or destination.exists() or not destination.parent.is_dir():
        raise ValueError("Use a new absolute output directory with an existing parent.")
    files = {}

    def serve_file(value):
        source = Path(value)
        if not source.is_absolute() or not source.is_file():
            raise ValueError("Inputs must be existing absolute file paths.")
        key = f"/files/{len(files)}{source.suffix}"
        files[key] = source
        return ORIGIN + key

    payload = request.model_dump(mode="json")
    payload["model_url"] = serve_file(request.model)
    payload["model_name"] = Path(request.model).name
    for layer in payload["layers"]:
        layer["image"] = serve_file(layer["image"])
        if layer["mask"]:
            layer["mask"] = serve_file(layer["mask"])

    async def route_request(route):
        url = urlsplit(route.request.url)
        if f"{url.scheme}://{url.netloc}" != ORIGIN:
            await route.abort()
        elif url.path == "/":
            await route.fulfill(content_type="text/html", body="<!doctype html><title>IsleChain texture repaint</title>")
        elif url.path in files:
            await route.fulfill(path=files[url.path])
        else:
            await route.abort()

    async with asyncio.timeout(300), async_playwright() as playwright:
        channel = os.environ.get("ISLECHAIN_REPAINT_BROWSER", "msedge")
        browser = await playwright.chromium.launch(channel=channel, args=["--enable-unsafe-swiftshader"])
        try:
            page = await browser.new_page()
            await page.route("**/*", route_request)
            await page.goto(ORIGIN)
            await page.add_script_tag(path=ROOT / "static/js/texture-repaint-engine.js")
            result = await page.evaluate((ROOT / "tools/texture_repaint_worker.js").read_text("utf-8"), payload)
        finally:
            await browser.close()

    artifacts = {name: base64.b64decode(data, validate=True) for name, data in result.pop("files").items()}
    destination.mkdir()
    written = []
    try:
        for name, data in artifacts.items():
            path = destination / name
            with path.open("xb") as file:
                written.append(path)
                file.write(data)
    except OSError:
        for path in written:
            path.unlink()
        destination.rmdir()
        raise
    result["files"] = {name: str(destination / name) for name in artifacts}
    return result
