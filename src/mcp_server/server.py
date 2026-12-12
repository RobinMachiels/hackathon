"""FastMCP STDIO server exposing Assetto Corsa livery generation tools."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # pragma: no cover - mcp < 2.0 compatibility
    from mcp.server.fastmcp import FastMCP as MCPServer

from src.mcp_server import adapters
from src.schema import LiverySpec

logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("ac_livery_mcp")

mcp = MCPServer("ac-livery")


@mcp.tool()
def list_cars() -> dict[str, Any]:
    """List supported Assetto Corsa cars and report AC_CARS_DIR configuration."""
    return adapters.list_cars()


@mcp.tool()
def lookup_brand(company_name: str) -> dict[str, Any]:
    """Mode A: ALWAYS call this first for real brands (IKEA, Spotify, Red Bull, etc.).

    Fetches the real transparent brand logo PNG and official hex palette, returning
    ready-to-use LiverySpec defaults including ``logo_path``. Pass that ``logo_path``
    directly into ``generate_car_skin(...)``.
    """
    return adapters.lookup_brand(company_name)


@mcp.tool()
def generate_custom_art(prompt: str, kind: str = "logo") -> dict[str, Any]:
    """Mode B ONLY: generate custom/fictional PNG artwork via Pollinations.ai.

    Do NOT use this for real companies or brands (use ``lookup_brand`` instead).
    """
    return adapters.generate_custom_art(prompt=prompt, kind=kind)


@mcp.tool()
def generate_car_skin(
    skin_name: str,
    brand_name: str,
    primary_color: str,
    accent_color: str,
    car_id: str = "abarth500",
    skin_folder_name: Optional[str] = None,
    text_color: str = "#F5F5F5",
    logo_path: Optional[str] = None,
    pattern_path: Optional[str] = None,
    plate_text: str = "CUSTOM",
    country_code: str = "BE",
    country_name: str = "Belgium",
    driver_name: str = "Custom Driver",
    team_name: str = "Custom Racing",
    car_number: str = "01",
    base_skin: str = "black_red",
) -> dict[str, Any]:
    """Compile and install an Assetto Corsa skin directly into AC_CARS_DIR.

    Supports pre-mapped cars (``abarth500``, ``bmw_1m``, ``ferrari_laferrari``,
    ``cky_bmw_m3_gt3_evo``) as well as other installed AC cars in ``AC_CARS_DIR``
    (auto-mapped on demand from their ``.kn5`` file). For real brands, pass the
    ``logo_path`` returned by ``lookup_brand(company_name)``.
    """
    adapters.validate_safe_segment(car_id, "car_id")

    if skin_folder_name is not None and skin_folder_name != "":
        adapters.validate_safe_segment(skin_folder_name, "skin_folder_name")
        resolved_folder = adapters.sanitize_identifier(skin_folder_name, fallback="")
        if not resolved_folder:
            raise ValueError(
                "Invalid skin_folder_name: must contain alphanumeric characters."
            )
    else:
        resolved_folder = adapters.sanitize_identifier(
            skin_name or brand_name, fallback="custom_skin"
        )

    if len(plate_text) > 8:
        raise ValueError(
            f"plate_text must be at most 8 characters (got {len(plate_text)}: {plate_text!r})."
        )

    spec = LiverySpec(
        car_id=car_id,
        skin_folder_name=resolved_folder,
        skin_name=skin_name,
        brand_name=brand_name,
        primary_color=primary_color,
        accent_color=accent_color,
        text_color=text_color,
        logo_path=logo_path,
        pattern_path=pattern_path,
        plate_text=plate_text,
        country_code=country_code,
        country_name=country_name,
        driver_name=driver_name,
        team_name=team_name,
        car_number=car_number,
        base_skin=base_skin,
    )
    return adapters.compile_skin(spec)


@mcp.tool()
def list_installed_skins(car_id: str = "abarth500") -> dict[str, Any]:
    """List all skins currently installed for the specified car_id."""
    return adapters.list_installed_skins(car_id=car_id)


def main() -> None:
    logger.info("Starting AC Livery MCP STDIO server (repo=%s)", REPO_ROOT)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
