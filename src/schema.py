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
