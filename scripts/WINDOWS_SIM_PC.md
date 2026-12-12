# Windows Gaming PC Setup & Demo Guide

Quick-start guide for setting up the **AC Livery MCP** server on the Windows sim rig, passing the **12:30 checkpoint**, and running the live **Assetto Corsa** demo.

---

## 1. Windows Gaming PC Setup

### Prerequisites
- **Python 3.10+** (installed and on `PATH` or available via `py -3`)
- **Git** for Windows
- **Assetto Corsa** installed via Steam (with `abarth500` present under `content\cars\abarth500`)
- **Claude Desktop** and/or **Antigravity** installed on the sim PC

### One-Command Setup
Open PowerShell inside the `hackathon` repository root and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup_windows.ps1
```

If Assetto Corsa is installed in a non-standard folder that Steam's `libraryfolders.vdf` does not list, pass `-AcCarsDir` explicitly:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup_windows.ps1 -AcCarsDir "D:\Games\Assetto Corsa\content\cars"
```

What `setup_windows.ps1` does:
1. Verifies Python 3.10+.
2. Creates `.venv` and installs `requirements.txt`.
3. Auto-detects `assettocorsa\content\cars` via Steam registry keys and `libraryfolders.vdf` (unless `-AcCarsDir` is provided).
4. Writes `.env` with `AC_CARS_DIR=...`.
5. Runs `.venv\Scripts\python.exe scripts\test_mcp_stdio.py` (using an isolated temp `AC_CARS_DIR` so your real AC install stays clean).
6. Prints ready-to-paste JSON snippets for **Claude Desktop** (`%APPDATA%\Claude\claude_desktop_config.json`) and **Antigravity**.

### Connect Your AI Client
1. Paste the printed JSON into:
   - **Claude Desktop:** `%APPDATA%\Claude\claude_desktop_config.json`
   - **Antigravity:** MCP server settings (`mcpServers`)
2. Restart Claude Desktop (fully quit from the system tray) or reload MCP servers in Antigravity.
3. Confirm all 5 tools appear: `list_cars`, `lookup_brand`, `generate_custom_art`, `generate_car_skin`, `list_installed_skins`.

---

## 2. 12:30 Checkpoint Verification Steps

Run these checks on the Windows gaming PC before merging branches:

1. **Automated STDIO smoke test (all 5 tools + DDS check):**
   ```powershell
   .\.venv\Scripts\python.exe .\scripts\test_mcp_stdio.py
   ```
   Expected: exits `0` with `[PASS] verify_skin() passed all ... checks`.

2. **Skin validator against the reference Abarth 500 skin:**
   ```powershell
   .\.venv\Scripts\python.exe .\scripts\verify_skin.py .\abarth500\abarth500\skins\black_red
   ```
   Expected: exits `0` (`[PASS]`).

3. **Verify real `AC_CARS_DIR` detection in client:**
   - In Claude Desktop / Antigravity, ask: *"Run `list_cars` and tell me the configured Assetto Corsa cars path."*
   - Confirm `"ac_cars_dir_configured": true` and `"ac_cars_dir"` points to your real `...\assettocorsa\content\cars`.

4. **Verify dummy skin write & cleanup (optional dry run):**
   - Ask the client to generate a dummy skin (`test_checkpoint_skin`), run:
     ```powershell
     .\.venv\Scripts\python.exe .\scripts\verify_skin.py "<AC_CARS_DIR>\abarth500\skins\test_checkpoint_skin"
     ```
   - Delete `<AC_CARS_DIR>\abarth500\skins\test_checkpoint_skin` once confirmed.

---

## 3. Live Assetto Corsa Demo Checklist

### Pre-Demo Prep (10 minutes before recording/pitch)
- [ ] Pull latest `master` after team merge and re-run `.\.venv\Scripts\python.exe .\scripts\test_mcp_stdio.py`.
- [ ] Confirm `.env` points to the real `...\assettocorsa\content\cars` folder.
- [ ] Confirm internet access works on the sim PC (for Mode A logo lookup and Mode B Pollinations.ai).
- [ ] Open **Content Manager** (or Assetto Corsa launcher) and pre-select **Abarth 500 EsseEsse** (`abarth500`) so switching skins is instant.
- [ ] Close/remove any temporary test skins so the skin picker is clean.
- [ ] Start screen recording (OBS / Xbox Game Bar) capturing both the AI chat window and Content Manager / Assetto Corsa.

### Mode A Demo (Brand Auto-Generator)
- [ ] Prompt AI client: *"Make a Spotify Abarth 500"* (or *"Make a Red Bull Abarth 500"*).
- [ ] Show the tool calls completing (`lookup_brand` -> `generate_car_skin` -> `list_installed_skins`).
- [ ] Optionally run `.\.venv\Scripts\python.exe .\scripts\verify_skin.py "<AC_CARS_DIR>\abarth500\skins\spotify_racing"` in a terminal split.
- [ ] Refresh/re-open the skin dropdown in Content Manager (or re-select the car in AC) — confirm **Spotify Racing** appears with `preview.jpg` and `livery.png`.
- [ ] Load **Showroom** or **Practice** on track and inspect:
  - [ ] Primary & accent body colors + metallic detail sheen (DXT5 alpha preserved)
  - [ ] Hood logo upright, side doors/stripes oriented cleanly
  - [ ] Custom license plate text & country badge (`Plate_D.dds` / `Plate_NM.dds`)

### Mode B Demo (Custom Preferences + Pollinations.ai)
- [ ] Prompt AI client with custom colors, driver name, plate text (<= 8 chars), and a custom AI logo/pattern prompt (e.g., *"Make a cyberpunk neon phoenix Abarth 500 with matte purple body, cyan stripes, plate NEON01"*).
- [ ] Show `generate_custom_art` generating the custom PNG and `generate_car_skin` compiling the `.dds` textures.
- [ ] Switch to the new skin in Assetto Corsa Showroom / Track and capture final beauty shot.
