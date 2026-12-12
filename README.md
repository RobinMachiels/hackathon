# AC Livery MCP — AI-Powered Assetto Corsa Car Skin Generator

An **MCP (Model Context Protocol) server** in Python that lets any AI client (Claude Desktop, Claude Code, Antigravity) generate and install custom-branded **Assetto Corsa** car liveries directly into the game folder.

- **Mode A (Brand Auto-Generator):** Ask for any company/brand (e.g., *"Make a Spotify Abarth 500"* or *"Make a Red Bull car"*) → automatically fetches official brand colors & real logo, compiles game-ready `.dds` textures, and installs the skin directly into Assetto Corsa.
- **Mode B (Custom Preferences + AI Art):** Choose your own primary/accent colors, stripe style, custom license plate text, driver name, racing number, and either upload a logo **or generate a custom logo/pattern for free via [Pollinations.ai](https://pollinations.ai)** → installs straight into Assetto Corsa.

---

## Architecture

```text
AI Client (Claude Desktop / Claude Code / Antigravity)
        │  MCP (STDIO — runs locally on the Windows gaming PC)
        ▼
src/mcp_server/server.py            [Person 3]
   ├── list_cars()                  ──▶ templates/*.json              [Person 1]
   ├── lookup_brand(company)        ──▶ src/brand/resolver.py         [Person 2]
   ├── generate_custom_art(prompt)  ──▶ src/brand/pollinations.py     [Person 2]
   └── generate_car_skin(spec)      ──▶ src/engine/compiler.py        [Person 1]
                                                │
                                                ▼
                         <AC_CARS_DIR>/<car_id>/skins/<skin_folder_name>/
                         (SkinBase_DEFAULT.dds, Plate_D/NM.dds, ac_crew.dds, ...)
```

---

## 3-Person Work Split (Zero Merge Conflicts)

Each teammate owns **strictly separate folders** and works on their own branch. Never edit files inside another teammate's folder.

| Teammate | Branch | Owned Folder(s) | Core Deliverable |
|---|---|---|---|
| **Person 1 — Skin Compiler** | `feat/skin-engine` | `src/engine/`, `templates/` | Takes a `LiverySpec` + logo PNG → outputs byte-accurate Assetto Corsa `.dds` files (`SkinBase_DEFAULT.dds` DXT5 with preserved alpha, `Plate_D.dds` & `Plate_NM.dds` DXT1, `ac_crew.dds` DXT3, `MAT_plancia.dds` DXT5) + `livery.png`, `preview.jpg`, `ui_skin.json`, `skin.ini`. |
| **Person 2 — Brand & Pollinations.ai** | `feat/brand-resolver` | `src/brand/` | **Mode A:** fetches real transparent company logos (Logo.dev / Wikimedia / HD favicon) + official hex palette. **Mode B:** generates custom logos/patterns via **Pollinations.ai** (`image.pollinations.ai/prompt/...`) with automatic corner-floodfill background removal and monogram fallback. |
| **Person 3 — MCP Server & Sim PC** | `feat/mcp-server` | `src/mcp_server/`, `scripts/` | Builds the Python **FastMCP (STDIO)** server exposing `list_cars`, `lookup_brand`, `generate_custom_art`, `generate_car_skin`, `list_installed_skins`. Connects it to Claude/Antigravity on the **Windows gaming PC**, verifies live loading in Assetto Corsa, and captures the demo video. |

---

## Repo Structure

```text
hackathon/
├── README.md
├── requirements.txt                  # mcp, pillow, numpy, requests, pydantic, python-dotenv
├── .env.example                      # AC_CARS_DIR=C:\Program Files (x86)\...\content\cars
├── templates/
│   └── abarth500.json                # [Person 1] Verified UV zones, texture names, DDS formats
├── src/
│   ├── schema.py                     # [SHARED - LOCKED] LiverySpec Pydantic contract
│   ├── engine/                       # [Person 1] DDS & UV texture compiler
│   │   ├── compiler.py
│   │   ├── dds_utils.py
│   │   └── plate_gen.py
│   ├── brand/                        # [Person 2] Mode A brand lookup + Mode B Pollinations.ai
│   │   ├── resolver.py
│   │   └── pollinations.py
│   └── mcp_server/                   # [Person 3] FastMCP STDIO server
│       └── server.py
└── abarth500/                        # Full reference car assets (already in repo)
```

---

## Shared Contract (`src/schema.py`)

Both **Mode A** and **Mode B** produce this exact `LiverySpec` JSON before calling `compile_skin(spec)`:

```python
from typing import Literal, Optional
from pydantic import BaseModel

class LiverySpec(BaseModel):
    car_id: str = "abarth500"
    skin_folder_name: str              # e.g. "spotify_racing" (lowercase, underscores only)
    skin_name: str                     # Display name in AC menu, e.g. "Spotify Racing"
    brand_name: str                    # Wordmark on stripes/hood/doors, e.g. "Spotify"
    primary_color: str                 # Hex body color, e.g. "#121212"
    accent_color: str                  # Hex stripe/mirror/dash color, e.g. "#1DB954"
    text_color: str = "#F5F5F5"        # Hex wordmark color
    logo_path: Optional[str] = None    # Local PNG path (fetched logo, Pollinations PNG, or None -> auto-monogram)
    pattern_path: Optional[str] = None # Optional Pollinations.ai custom texture overlay (Mode B)
    plate_text: str = "CUSTOM"         # Max 8 characters
    country_code: str = "BE"           # 2-letter plate badge
    country_name: str = "Belgium"
    driver_name: str = "Custom Driver"
    team_name: str = "Custom Racing"
    car_number: str = "01"
    base_skin: Literal["black_red", "0_white_scorpion"] = "black_red"
```

---

## MCP Tools (`src/mcp_server/server.py`)

| Tool | Mode | Purpose |
|---|---|---|
| `list_cars()` | A & B | Lists supported cars from `templates/` and checks `AC_CARS_DIR`. |
| `lookup_brand(company_name)` | A | Fetches real brand logo PNG + hex palette; returns ready-to-use `LiverySpec` defaults. |
| `generate_custom_art(prompt, kind)` | B | Calls **Pollinations.ai** (`kind="logo"` or `"pattern"`), strips solid background for logos, saves PNG locally, and returns `logo_path` / `pattern_path`. |
| `generate_car_skin(spec)` | A & B | Compiles all `.dds`, `.png`, `.jpg`, `.json`, `.ini` files directly into `<AC_CARS_DIR>/<car_id>/skins/<skin_folder_name>/`. |
| `list_installed_skins(car_id)` | A & B | Lists skins currently installed for a car to verify creation. |

---

## Pollinations.ai Guidelines (Mode B + Fallback)

- **Endpoint:** `https://image.pollinations.ai/prompt/{url_encoded_prompt}?width=512&height=512&nologo=true` (free, no API key required).
- **Use for Mode B custom logos & patterns:** Prompt logos with `"flat minimalist vector logo icon of <subject> on pure solid white background, centered, bold shapes, no text"` and run corner flood-fill / chroma-key transparency removal in Pillow/NumPy.
- **Mode A real brands:** Prefer real logo lookup first so trademarks (Spotify, Red Bull, IKEA) are crisp and accurate; fall back to Pollinations.ai or a clean monogram if no real logo is found.
- **Always set a timeout (15s)** and automatic fallback so a slow response never stalls the live demo.

---

## Key Technical Rules (Don't Break These!)

1. **Preserve the Alpha Channel on `SkinBase_DEFAULT.dds`:** In Assetto Corsa's `ksPerPixelMultiMap` shader, Alpha is the **metallic/detail mask**, NOT transparency. Always re-attach the base skin's original Alpha channel before saving as DXT5 with 6 mipmaps.
2. **Verified Abarth 500 UV Orientations (already tested in 3D):**
   - Left door & stripe: rotated `+90°` (CCW)
   - Right door & stripe: rotated `-90°` (CW)
   - Hood: upright (`0°`)
   - Roof & Rear hatch: rotated `-90°` (CW)
3. **Never touch `.kn5` files:** Assetto Corsa loads new skins automatically from `content/cars/<car_id>/skins/<skin_name>/`.

---

## 5-Hour Hackathon Schedule (Until 16:00)

- **11:30 – 12:30:** Parallel build on branches (`feat/skin-engine`, `feat/brand-resolver`, `feat/mcp-server`). **12:30 checkpoint:** Person 3 verifies dummy MCP STDIO call on the Windows gaming PC.
- **12:30 – 13:30:** First merge to `master` → end-to-end test: *"Make a Spotify Abarth 500"* → car appears in Assetto Corsa.
- **13:30 – 14:45:** Test 3–4 real brands (Mode A) + 1–2 custom Pollinations.ai cars (Mode B). Polish contrast, sizing, and error handling.
- **14:45 – 15:30:** **Feature freeze.** Record live demo video inside Assetto Corsa.
- **15:30 – 16:00:** Final push & pitch rehearsal.

---

## Quickstart (Windows Gaming PC & Mac)

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

Configure `AC_CARS_DIR` in `.env` (or directly in your MCP client config):

```env
AC_CARS_DIR=C:\Program Files (x86)\Steam\steamapps\common\assettocorsa\content\cars
```

### MCP Client Config (Claude Desktop / Antigravity — STDIO)

```json
{
  "mcpServers": {
    "ac-livery": {
      "command": "C:\\path\\to\\hackathon\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\hackathon\\src\\mcp_server\\server.py"],
      "env": {
        "AC_CARS_DIR": "C:\\Program Files (x86)\\Steam\\steamapps\\common\\assettocorsa\\content\\cars"
      }
    }
  }
}
```
