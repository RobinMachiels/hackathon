"""End-to-end STDIO MCP client smoke test for AC Livery MCP server.

Spawns `src/mcp_server/server.py` over STDIO using `mcp`, verifies all 5 tools
are registered, invokes each tool, validates structured JSON responses, and
runs `verify_skin` on the generated skin directory.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
SERVER_PATH = REPO_ROOT / "src" / "mcp_server" / "server.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from verify_skin import verify_skin  # noqa: E402

EXPECTED_TOOLS = (
    "list_cars",
    "lookup_brand",
    "generate_custom_art",
    "generate_car_skin",
    "list_installed_skins",
)

SMOKE_SKIN_FOLDER = "test_spotify_smoke"


def _parse_tool_result(result: Any, tool_name: str) -> dict[str, Any]:
    """Extract and validate a JSON dict from an MCP CallToolResult."""
    is_error = getattr(result, "is_error", None)
    if is_error is None:
        is_error = getattr(result, "isError", False)
    if is_error:
        texts = [
            getattr(item, "text", str(item))
            for item in (getattr(result, "content", None) or [])
        ]
        raise AssertionError(f"{tool_name} returned is_error=True: {' | '.join(texts)}")

    content = getattr(result, "content", None) or []
    for item in content:
        text = getattr(item, "text", None)
        if isinstance(text, str) and text.strip():
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                if parsed.get("status") in ("error", "failed"):
                    raise AssertionError(f"{tool_name} returned error status: {parsed}")
                return parsed

    structured = getattr(result, "structured_content", None)
    if structured is None:
        structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        payload = structured.get("result", structured)
        if isinstance(payload, dict):
            if payload.get("status") in ("error", "failed"):
                raise AssertionError(f"{tool_name} returned error status: {payload}")
            return payload

    raw_texts = [getattr(item, "text", repr(item)) for item in content]
    raise AssertionError(
        f"{tool_name} did not return a structured JSON object. Raw content: {raw_texts}"
    )


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


async def run_smoke_test(ac_cars_dir: Path) -> Path:
    """Connect to the STDIO MCP server, test all 5 tools, and verify output skin."""
    _assert(SERVER_PATH.is_file(), f"MCP server file not found: {SERVER_PATH}")

    env = os.environ.copy()
    env["AC_CARS_DIR"] = str(ac_cars_dir)
    env["PYTHONUNBUFFERED"] = "1"

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_PATH)],
        env=env,
        cwd=str(REPO_ROOT),
    )

    print(f"[1/7] Spawning STDIO MCP server: {sys.executable} {SERVER_PATH}")
    print(f"      Isolated AC_CARS_DIR={ac_cars_dir}")

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            # 1. list_tools
            tools_response = await session.list_tools()
            tools_by_name = {tool.name: tool for tool in tools_response.tools}
            missing_tools = [name for name in EXPECTED_TOOLS if name not in tools_by_name]
            _assert(
                not missing_tools,
                f"Missing MCP tools: {missing_tools}. Found: {sorted(tools_by_name)}",
            )
            print(f"[2/7] list_tools() OK: {', '.join(EXPECTED_TOOLS)}")

            # 2. list_cars
            cars_res = await session.call_tool("list_cars", {})
            cars_data = _parse_tool_result(cars_res, "list_cars")
            cars_list = cars_data.get("cars")
            _assert(
                isinstance(cars_list, list) and len(cars_list) > 0,
                f"list_cars returned empty/invalid cars list: {cars_data}",
            )
            car_ids = [
                c.get("car_id") if isinstance(c, dict) else str(c)
                for c in cars_list
            ]
            _assert(
                "abarth500" in car_ids,
                f"Expected 'abarth500' in list_cars output, got: {cars_data}",
            )
            _assert(
                "ac_cars_dir" in cars_data,
                f"Expected 'ac_cars_dir' in list_cars output, got: {cars_data}",
            )
            print(
                f"[3/7] list_cars() OK: cars={car_ids}, "
                f"ac_cars_dir_configured={cars_data.get('ac_cars_dir_configured')}"
            )

            # 3. lookup_brand
            brand_res = await session.call_tool("lookup_brand", {"company_name": "Spotify"})
            brand_data = _parse_tool_result(brand_res, "lookup_brand")
            livery_defaults = brand_data.get("livery_defaults") or {}
            primary_color = (
                brand_data.get("primary_color")
                or livery_defaults.get("primary_color")
                or brand_data.get("colors", {}).get("primary")
            )
            accent_color = (
                brand_data.get("accent_color")
                or livery_defaults.get("accent_color")
                or brand_data.get("colors", {}).get("accent")
            )
            _assert(
                isinstance(primary_color, str) and primary_color.startswith("#"),
                f"lookup_brand missing valid primary_color: {brand_data}",
            )
            _assert(
                isinstance(accent_color, str) and accent_color.startswith("#"),
                f"lookup_brand missing valid accent_color: {brand_data}",
            )
            print(
                f"[4/7] lookup_brand('Spotify') OK: "
                f"primary={primary_color}, accent={accent_color}, mock={brand_data.get('mock')}"
            )

            # 4. generate_custom_art
            art_res = await session.call_tool(
                "generate_custom_art",
                {
                    "prompt": "minimalist green circular soundwave icon",
                    "kind": "logo",
                },
            )
            art_data = _parse_tool_result(art_res, "generate_custom_art")
            logo_path_str = art_data.get("logo_path") or art_data.get("path")
            _assert(
                isinstance(logo_path_str, str) and len(logo_path_str) > 0,
                f"generate_custom_art did not return logo_path/path: {art_data}",
            )
            logo_path = Path(logo_path_str)
            _assert(
                logo_path.is_file() and logo_path.stat().st_size > 0,
                f"Generated art file does not exist or is empty: {logo_path}",
            )
            print(f"[5/7] generate_custom_art() OK: {logo_path}")

            # 5. generate_car_skin
            skin_payload: dict[str, Any] = {
                "car_id": "abarth500",
                "skin_folder_name": SMOKE_SKIN_FOLDER,
                "skin_name": "Test Spotify Smoke",
                "brand_name": brand_data.get("brand_name", "Spotify"),
                "primary_color": primary_color,
                "accent_color": accent_color,
                "text_color": brand_data.get("text_color", "#F5F5F5"),
                "logo_path": str(logo_path),
                "plate_text": "SPOTIFY",
                "country_code": "SE",
                "country_name": "Sweden",
                "driver_name": "Smoke Tester",
                "team_name": "Spotify Racing",
                "car_number": "24",
                "base_skin": "black_red",
            }
            skin_tool = tools_by_name["generate_car_skin"]
            skin_schema = (
                getattr(skin_tool, "input_schema", None)
                or getattr(skin_tool, "inputSchema", None)
                or {}
            )
            skin_schema_props = skin_schema.get("properties", {})
            if "spec" in skin_schema_props and "car_id" not in skin_schema_props:
                call_args: dict[str, Any] = {"spec": skin_payload}
            else:
                call_args = skin_payload

            skin_res = await session.call_tool("generate_car_skin", call_args)
            skin_data = _parse_tool_result(skin_res, "generate_car_skin")

            expected_skin_dir = ac_cars_dir / "abarth500" / "skins" / SMOKE_SKIN_FOLDER
            reported_skin_dir = (
                skin_data.get("skin_dir")
                or skin_data.get("output_dir")
                or skin_data.get("skin_path")
            )
            skin_dir = Path(reported_skin_dir) if reported_skin_dir else expected_skin_dir
            _assert(
                skin_dir.is_dir(),
                f"Generated skin directory not found: {skin_dir} (response: {skin_data})",
            )
            print(f"[6/7] generate_car_skin() OK: {skin_dir}")

            # 6. list_installed_skins
            installed_res = await session.call_tool(
                "list_installed_skins", {"car_id": "abarth500"}
            )
            installed_data = _parse_tool_result(installed_res, "list_installed_skins")
            skins_list = installed_data.get("skins")
            _assert(
                isinstance(skins_list, list),
                f"list_installed_skins returned invalid skins list: {installed_data}",
            )
            installed_names = [
                s.get("skin_folder_name") or s.get("folder") or s.get("name")
                if isinstance(s, dict)
                else str(s)
                for s in skins_list
            ]
            _assert(
                SMOKE_SKIN_FOLDER in installed_names,
                f"Expected '{SMOKE_SKIN_FOLDER}' in list_installed_skins: {installed_data}",
            )
            print(
                f"[7/7] list_installed_skins('abarth500') OK: found {SMOKE_SKIN_FOLDER} "
                f"({len(installed_names)} skin(s))"
            )

    # 7. Verify generated skin files and DDS headers
    report = verify_skin(skin_dir)
    if not report["ok"]:
        raise AssertionError(
            f"verify_skin failed on {skin_dir}: {report['errors']}"
        )
    print(f"[PASS] verify_skin() passed all {len(report['checks'])} checks on {skin_dir}")
    return skin_dir


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="End-to-end STDIO MCP smoke test for AC Livery MCP server."
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="Keep generated test skin and temporary AC_CARS_DIR after test finishes.",
    )
    parser.add_argument(
        "--ac-cars-dir",
        type=Path,
        default=None,
        help=(
            "Optional AC_CARS_DIR override for test output. Defaults to an isolated "
            "temporary directory so real Assetto Corsa installs are never modified."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    created_temp_dir: Path | None = None
    if args.ac_cars_dir is not None:
        ac_cars_dir = args.ac_cars_dir.expanduser().resolve()
        ac_cars_dir.mkdir(parents=True, exist_ok=True)
    else:
        created_temp_dir = Path(tempfile.mkdtemp(prefix="ac_livery_smoke_"))
        ac_cars_dir = created_temp_dir

    generated_skin_dir: Path | None = None
    try:
        generated_skin_dir = asyncio.run(run_smoke_test(ac_cars_dir))
        if args.keep:
            print(f"[KEEP] Smoke test artifacts preserved at: {ac_cars_dir}")
        return 0
    except Exception as exc:
        print(f"[FAIL] MCP STDIO smoke test failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if not args.keep:
            if created_temp_dir is not None and created_temp_dir.exists():
                shutil.rmtree(created_temp_dir, ignore_errors=True)
            elif generated_skin_dir is not None and generated_skin_dir.exists():
                shutil.rmtree(generated_skin_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
