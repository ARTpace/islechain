"""Local stdio MCP adapter for IsleChain generation APIs."""
import asyncio
import os
from pathlib import Path
import re
import json
from urllib.parse import quote, unquote, urlsplit

import httpx
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from texture_repaint_mcp import RepaintRequest, repaint

MODEL = "/api/game-projects/{project_id}/model3d"
RODIN = "/api/rodin3d"
MATERIAL = "/api/materials/{canvas_id}/jobs"
ROUTES = {
    "list_image_workflows": ("GET", "/api/workflows/builtin", "List built-in image workflows."),
    "get_image_workflow": ("GET", "/api/workflows/{name}", "Get parameters for a named image workflow."),
    "run_image_workflow": ("POST", "/api/workflows/{workflow_name}/run", "Run a configured image workflow with its parameter overrides."),
    "list_generation_providers": ("GET", "/api/providers", "List configured generation providers, without credentials."),
    "list_provider_models": ("GET", "/api/providers/models", "List generation models for a provider ID."),
    "generate_image": ("POST", "/api/canvas-image-tasks", "Generate or edit images, including color textures. May consume provider credits."),
    "image_status": ("GET", "/api/canvas-image-tasks/{task_id}", "Get image generation status and output URLs."),
    "list_video_models": ("GET", "/api/chat-video/models", "List available video models."),
    "generate_video": ("POST", "/api/chat-video/tasks", "Generate video. May consume provider credits."),
    "video_status": ("GET", "/api/chat-video/tasks/{task_id}", "Get video status and output URLs."),
    "list_canvases": ("GET", "/api/canvases", "List canvases for the current account."),
    "get_canvas": ("GET", "/api/canvases/{canvas_id}", "Get canvas data and referenced image URLs."),
    "save_canvas": ("PUT", "/api/canvases/{canvas_id}", "Save canvas content, including references used by PBR jobs. Read the canvas before editing it."),
    "list_material_presets": ("GET", "/api/materials/presets", "List PBR material presets."),
    "generate_pbr": ("POST", MATERIAL, "Compute PBR maps from a saved canvas image and optional normal map. Use a unique 32-character lowercase hex requestId."),
    "pbr_status": ("GET", MATERIAL + "/{job_id}", "Get PBR status and map URLs."),
    "export_material_to_designer": ("POST", MATERIAL + "/{job_id}/designer", "Send a completed material to Substance 3D Designer."),
    "list_game_projects": ("GET", "/api/game-projects", "List game projects for the current account."),
    "get_game_project": ("GET", "/api/game-projects/{project_id}", "Find project revision, asset IDs and model nodes."),
    "list_model_connections": ("GET", MODEL + "/connections", "List 3D provider connections without their credentials."),
    "list_model_animations": ("POST", MODEL + "/animations", "List available model animations."),
    "model_balance": ("POST", MODEL + "/balance", "Get remaining credits for a 3D connection."),
    "generate_model": ("POST", MODEL + "/jobs", "Submit text-to-3D, image-to-3D, retexture, remesh or animation. May consume provider credits."),
    "list_model_jobs": ("GET", MODEL + "/jobs", "List 3D jobs in a game project."),
    "model_status": ("GET", MODEL + "/jobs/{job_id}", "Get 3D job status."),
    "control_model_job": ("POST", MODEL + "/jobs/{job_id}/control/{action}", "Control a submitted 3D job."),
    "adopt_model": ("POST", MODEL + "/jobs/{job_id}/adopt", "Adopt a completed 3D model into its game project."),
    "generate_rodin_model": ("POST", RODIN + "/generate", "Generate a 3D model. Select provider img2threejs for local procedural modeling with a logged-in Codex CLI and dry_run=false. Other providers may consume credits."),
    "rodin_topology": ("POST", RODIN + "/topology", "Submit a Rodin topology job. May consume provider credits."),
    "redo_rodin_model": ("POST", RODIN + "/redo", "Redo a Rodin job. May consume provider credits."),
    "rodin_status": ("GET", RODIN + "/task/{task_id}", "Get Rodin job status and generated model URL."),
    "download_rodin_model": ("GET", RODIN + "/task/{task_id}/file", "Save a model as GLB, STL, OBJ, FBX or USDZ. For img2threejs, use fmt=source to save its ZIP package."),
    "download_model": ("GET", MODEL + "/jobs/{job_id}/preview", "Save a completed game model to a new local GLB file."),
}

DOWNLOADS = {"download_rodin_model", "download_model", "download_asset"}
UPLOADS = "upload_canvas_image"
ASSET_PATH = re.compile(r"^/(?:output|input|assets)/[^?#]+$")


def route_tool(name, method, path, description, document):
    operation = document["paths"][path][method.lower()]
    properties = {}
    required = []
    for parameter in operation.get("parameters", []):
        key = parameter["name"]
        if parameter["in"] not in ("path", "query") or key in ("token", "download"):
            continue
        properties[key] = parameter["schema"]
        if parameter.get("required"):
            required.append(key)
    body = operation.get("requestBody", {})
    if schema := body.get("content", {}).get("application/json", {}).get("schema"):
        properties["body"] = schema
        if body.get("required"):
            required.append("body")
    if name in DOWNLOADS:
        properties["destination"] = {"type": "string", "description": "Absolute path to a new local file."}
        required.append("destination")
    schemas = {}
    pending = [properties]
    while pending:
        for ref in re.findall(r'"#/components/schemas/([^"]+)"', json.dumps(pending.pop())):
            if ref not in schemas:
                schemas[ref] = document["components"]["schemas"][ref]
                pending.append(schemas[ref])
    return types.Tool(name=name, description=description, inputSchema={
        "type": "object", "properties": properties, "required": required,
        "additionalProperties": False, "components": {"schemas": schemas},
    })


def make_server(client):
    server = Server("islechain")
    catalog = None

    @server.list_tools()
    async def list_tools():
        nonlocal catalog
        if catalog is None:
            response = await client.get("/openapi.json")
            response.raise_for_status()
            document = response.json()
            catalog = [route_tool(name, *route, document) for name, route in ROUTES.items()]
            catalog.append(types.Tool(name="download_asset", description="Save an IsleChain image or material URL to a new local file.", inputSchema={
                "type": "object",
                "properties": {"url": {"type": "string"}, "destination": {"type": "string"}},
                "required": ["url", "destination"], "additionalProperties": False,
            }))
            catalog.append(types.Tool(name=UPLOADS, description="Upload a local image to a canvas and return its asset URL.", inputSchema={
                "type": "object",
                "properties": {"canvas_id": {"type": "string", "pattern": r"^[\w-]+$"}, "source": {"type": "string"}},
                "required": ["canvas_id", "source"], "additionalProperties": False,
            }))
            catalog.append(types.Tool(
                name="repaint_model_texture",
                description="Capture preset or custom model views. Supply edited view images and optional masks to project and bake UV maps and export GLB.",
                inputSchema=RepaintRequest.model_json_schema(),
            ))
        return catalog

    @server.call_tool()
    async def call_tool(name, arguments):
        if name == "repaint_model_texture":
            return await repaint(arguments)
        args = dict(arguments)
        if name == UPLOADS:
            source = Path(args["source"])
            if not source.is_absolute() or source.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                raise ValueError("source must be an absolute path to an image.")
            with source.open("rb") as image:
                response = await client.post("/api/canvases/" + quote(args["canvas_id"], safe="") + "/assets/upload",
                                             files={"files": (source.name, image)})
            response.raise_for_status()
            return response.json()
        destination = Path(args.pop("destination")) if name in DOWNLOADS else None
        body = args.pop("body", None)
        if name == "download_asset":
            method, path = "GET", args.pop("url")
            decoded = unquote(path)
            if not ASSET_PATH.fullmatch(decoded) or any(part in (".", "..") for part in decoded.split("/")) or "%" in decoded or "\\" in decoded:
                raise ValueError("Use a local asset URL returned by IsleChain.")
            path = quote(decoded, safe="/")
        else:
            method, path, _ = ROUTES[name]
            for field in re.findall(r"{(\w+)}", path):
                value = args.pop(field)
                if field in ("name", "workflow_name"):
                    allowed = all(re.fullmatch(r"[\w .-]+", part) and part not in (".", "..") for part in value.split("/"))
                else:
                    allowed = re.fullmatch(r"[\w-]+", value)
                if not allowed:
                    raise ValueError(f"Invalid {field}.")
                path = path.replace("{" + field + "}", quote(value, safe="/"))
        if name == "download_model":
            args["download"] = True
        if destination is not None:
            if not destination.is_absolute():
                raise ValueError("destination must be absolute.")
            async with client.stream(method, path, params=args) as response:
                response.raise_for_status()
                if response.headers.get("content-type", "").split(";")[0] in ("text/html", "application/json"):
                    raise ValueError("IsleChain did not return a downloadable asset.")
                with destination.open("xb") as file:
                    try:
                        async for chunk in response.aiter_bytes():
                            file.write(chunk)
                    except BaseException:
                        file.close()
                        destination.unlink()
                        raise
            return {"path": str(destination)}
        response = await client.request(method, path, params=args, json=body)
        if response.is_error:
            raise ValueError(f"IsleChain HTTP {response.status_code}: {response.text[:2000]}")
        result = response.json()
        if name == "list_generation_providers":
            public_fields = ("id", "name", "protocol", "enabled", "image_request_mode")
            return {"providers": [{key: row[key] for key in public_fields if key in row} for row in result["providers"]]}
        return result if isinstance(result, dict) else {"items": result}

    return server


async def main():
    base_url = os.environ.get("ISLECHAIN_URL", "http://127.0.0.1:7000")
    url = urlsplit(base_url)
    if url.scheme != "http" or url.hostname not in ("127.0.0.1", "::1", "localhost") or url.username or url.password or url.path not in ("", "/") or url.query or url.fragment:
        raise ValueError("ISLECHAIN_URL must be a local HTTP origin.")
    token = os.environ.get("ISLECHAIN_TOKEN", "").strip()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(base_url=base_url, headers=headers, trust_env=False, timeout=120) as client:
        server = make_server(client)
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
