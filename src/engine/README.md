# Skin Engine Compiler Tutorial

Quick guide for using the Assetto Corsa skin compiler (`src/engine/compiler.py`).

## 1. Setup

From the repository root:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

To install skins directly into Assetto Corsa, create a `.env` file in the repository root. If `AC_CARS_DIR` is not set, output is written to `./output/<car_id>/skins/<skin_folder_name>/`.

```env
AC_CARS_DIR=C:\Program Files (x86)\Steam\steamapps\common\assettocorsa\content\cars
```

## 2. Generate a Basic Skin (Auto-Monogram)

When `logo_path` is omitted (`None`), the compiler generates a circular monogram badge using the brand initials.

```python
from src.schema import LiverySpec
from src.engine import compile_skin

spec = LiverySpec(
    car_id="abarth500",
    skin_folder_name="spotify_racing",
    skin_name="Spotify Racing",
    brand_name="Spotify",
    primary_color="#121212",
    accent_color="#1DB954",
    text_color="#F5F5F5",
    plate_text="SPOTIFY",
    country_code="BE",
    country_name="Belgium",
    driver_name="Alex Rider",
    team_name="Spotify Racing",
    car_number="01",
    base_skin="black_red",  # or "0_white_scorpion"
)

result = compile_skin(spec)
print(result)
```

`compile_skin` returns a dict containing:
- `status`: `"ok"`
- `car_id`: car template ID
- `skin_folder_name`: normalized folder name
- `skin_name`: display name
- `output_dir`: resolved output folder path
- `used_ac_cars_dir`: whether `AC_CARS_DIR` was used
- `base_skin`: base skin used
- `files`: list of generated file paths

## 3. Generate a Skin with a Custom Logo and Pattern

Pass local PNG paths for `logo_path` (transparent logo) and/or `pattern_path` (texture overlay blended across the body). You can also override the destination folder with `output_dir`.

```python
from src.schema import LiverySpec
from src.engine import compile_skin

spec = LiverySpec(
    skin_folder_name="neon_wave",
    skin_name="Neon Wave",
    brand_name="Neon Wave",
    primary_color="#141824",
    accent_color="#00D4FF",
    logo_path="path/to/logo.png",
    pattern_path="path/to/pattern.png",
    plate_text="NEON01",
    base_skin="0_white_scorpion",
)

result = compile_skin(spec, output_dir="output/custom_test/neon_wave")
print(result)
```

## 4. What Gets Generated

Inside the output folder:

- `SkinBase_DEFAULT.dds` (2048x2048, DXT5, 6 mipmaps, base alpha metallic/detail mask preserved)
- `Plate_D.dds` and `Plate_NM.dds` (1024x256, DXT1, 9 mipmaps, custom plate diffuse + embossed normal map)
- `ac_crew.dds` (512x512, DXT3, 1 mipmap, tinted to `accent_color` with preserved alpha)
- `MAT_plancia.dds` (16x16, DXT5, 5 mipmaps, dashboard accent with preserved alpha)
- `metal_detail.dds` (32x32, BGRA32, copied directly from the base skin)
- `livery.png` (256x256 Assetto Corsa UI badge)
- `preview.jpg` (1022x575 showroom preview card)
- `ui_skin.json` (Assetto Corsa menu metadata)
- `skin.ini` (driver and crew defaults)

## 5. Quick PowerShell One-Liners

Run a smoke test:

```powershell
python -c "from src.schema import LiverySpec; from src.engine import compile_skin; print(compile_skin(LiverySpec(skin_folder_name='spotify_racing', skin_name='Spotify Racing', brand_name='Spotify', primary_color='#121212', accent_color='#1DB954', plate_text='SPOTIFY')))"
```

Export generated `.dds` files to PNG to inspect them without launching Assetto Corsa:

```powershell
python -c "from src.engine.dds_utils import read_dds_rgba; read_dds_rgba('output/abarth500/skins/spotify_racing/SkinBase_DEFAULT.dds').convert('RGB').save('output/check_body.png'); read_dds_rgba('output/abarth500/skins/spotify_racing/Plate_D.dds').convert('RGB').save('output/check_plate.png')"
```

## 6. Tweaking UV Placement

All normalized placement boxes (`box`, `stripe_box`, `logo_box`, `text_center`) and verified 3D rotation angles live in `templates/abarth500.json`. Edit those values and re-run `compile_skin` to reposition logos, wordmarks, or stripes without modifying Python code.

## Reference Files

- `src/schema.py` - `LiverySpec` Pydantic input contract
- `src/engine/compiler.py` - Main `compile_skin()` compiler
- `src/engine/dds_utils.py` - Pure Python + NumPy DDS reader and DXT1/DXT3/DXT5 encoder
- `src/engine/plate_gen.py` - License plate diffuse and normal map generator
- `templates/abarth500.json` - Car DDS specs, UV zones, and `skin.ini` defaults
