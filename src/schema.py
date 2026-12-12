from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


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
    plate_text: str = Field(default="CUSTOM", max_length=8)
    country_code: str = Field(default="BE", max_length=2)
    country_name: str = "Belgium"
    driver_name: str = "Custom Driver"
    team_name: str = "Custom Racing"
    car_number: str = "01"
    base_skin: Literal["black_red", "0_white_scorpion"] = "black_red"

    @field_validator("skin_folder_name")
    @classmethod
    def normalize_folder_name(cls, v: str) -> str:
        cleaned = v.strip().lower().replace(" ", "_").replace("-", "_")
        cleaned = "".join(ch for ch in cleaned if ch.isalnum() or ch == "_")
        if not cleaned:
            raise ValueError("skin_folder_name must contain at least one alphanumeric character")
        return cleaned

    @field_validator("primary_color", "accent_color", "text_color")
    @classmethod
    def normalize_hex_color(cls, v: str) -> str:
        s = v.strip()
        if not s.startswith("#"):
            s = f"#{s}"
        if len(s) == 4:
            s = f"#{s[1]*2}{s[2]*2}{s[3]*2}"
        if len(s) != 7:
            raise ValueError(f"Invalid hex color: {v!r}")
        try:
            int(s[1:], 16)
        except ValueError as exc:
            raise ValueError(f"Invalid hex color: {v!r}") from exc
        return s.upper()

    @field_validator("plate_text")
    @classmethod
    def normalize_plate_text(cls, v: str) -> str:
        return v.strip().upper()[:8]

    @field_validator("country_code")
    @classmethod
    def normalize_country_code(cls, v: str) -> str:
        return v.strip().upper()[:2]
