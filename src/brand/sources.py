from dataclasses import dataclass
from html.parser import HTMLParser
import io
import os
import re
import time
from typing import Iterator, Optional
from urllib.parse import quote, urljoin, urlparse

from PIL import Image
import requests


USER_AGENT = "ACLiveryMCP/1.0 (https://github.com/ac-livery-mcp; hackathon)"

_WIKIDATA_API = "https://www.wikidata.org/w/api.php"
_COMMONS_API = "https://commons.wikimedia.org/w/api.php"
_HTML_MAX_BYTES = 64 * 1024

# qids for companies, brands, and organizations used to rank wikidata candidates
_ORG_QIDS = {
    "Q4830453",   # business
    "Q783794",    # company
    "Q6881511",   # enterprise
    "Q891723",    # public company
    "Q43229",     # organization
    "Q431289",    # brand
    "Q167037",    # corporation
    "Q15911314",  # association
    "Q786820",    # automobile manufacturer
    "Q46970",     # airline
    "Q161726",    # multinational corporation
    "Q134161",    # joint-stock company
    "Q219577",    # holding company
    "Q507619",    # retail chain
    "Q7397",      # software
    "Q35127",     # website
    "Q18127",     # record label
    "Q2085381",   # publisher
    "Q1269299",   # video game developer
    "Q210167",    # video game publisher
    "Q1762059",   # film studio
    "Q15640053",  # motorsport team
}

_NON_ORG_QIDS = {
    "Q4167410",   # wikimedia disambiguation page
    "Q5",         # human
    "Q11424",     # film
    "Q7366",      # song
    "Q482994",    # album
    "Q5398426",   # television series
    "Q101352",    # family name
    "Q202444",    # given name
}

_ORG_DESC_KEYWORDS = (
    "company",
    "brand",
    "corporation",
    "enterprise",
    "organization",
    "organisation",
    "manufacturer",
    "retailer",
    "software",
    "platform",
    "streaming",
    "service",
    "multinational",
    "conglomerate",
    "automaker",
    "airline",
    "beverage",
    "energy drink",
    "motorsport",
    "racing",
    "bank",
    "chain",
    "subsidiary",
    "supermarket",
    "trademark",
)

_NON_ORG_DESC_KEYWORDS = (
    "disambiguation",
    "surname",
    "family name",
    "given name",
    "episode",
    "song by",
    "album by",
    "film by",
    "novel by",
)


@dataclass
class LogoCandidate:
    source: str
    raw_bytes: bytes
    url: str
    domain: Optional[str]
    remove_bg_hint: bool = True


# ---------- Shared helpers ----------


def _headers(extra: Optional[dict[str, str]] = None) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    if extra:
        headers.update(extra)
    return headers


def _alnum_slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _extract_domain(url_or_domain: Optional[str]) -> Optional[str]:
    if not url_or_domain:
        return None
    raw = url_or_domain.strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    host = (parsed.hostname or "").strip().lower()
    if host.startswith("www."):
        host = host[4:]
    if not host or "." not in host or any(ch.isspace() for ch in host):
        return None
    return host


def _remaining(deadline: float) -> float:
    return max(0.0, deadline - time.monotonic())


def _is_svg_response(content_type: str, data: bytes) -> bool:
    if "svg" in content_type.lower():
        return True
    head = data[:256].lstrip().lower()
    return head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:1024].lower())


# ---------- Wikidata metadata resolution ----------


def _extract_preferred_string_claim(claims: dict, prop: str) -> Optional[str]:
    entries = claims.get(prop) or []
    best_val: Optional[str] = None
    best_rank = -1
    rank_order = {"preferred": 2, "normal": 1, "deprecated": 0}
    for claim in entries:
        rank_name = claim.get("rank", "normal")
        if rank_name == "deprecated":
            continue
        snak = claim.get("mainsnak") or {}
        if snak.get("snaktype") != "value":
            continue
        val = (snak.get("datavalue") or {}).get("value")
        if isinstance(val, str) and val.strip():
            rank_score = rank_order.get(rank_name, 1)
            if rank_score > best_rank:
                best_rank = rank_score
                best_val = val.strip()
    return best_val


def _extract_p31_qids(claims: dict) -> set[str]:
    qids: set[str] = set()
    for claim in claims.get("P31") or []:
        if claim.get("rank") == "deprecated":
            continue
        snak = claim.get("mainsnak") or {}
        val = (snak.get("datavalue") or {}).get("value")
        if isinstance(val, dict) and isinstance(val.get("id"), str):
            qids.add(val["id"])
    return qids


def _get_entity_label(entity: dict, fallback: str) -> str:
    labels = entity.get("labels") or {}
    en_label = (labels.get("en") or {}).get("value")
    if isinstance(en_label, str) and en_label.strip():
        return en_label.strip()
    for item in labels.values():
        val = item.get("value") if isinstance(item, dict) else None
        if isinstance(val, str) and val.strip():
            return val.strip()
    return fallback


def _get_entity_description(entity: dict) -> str:
    descs = entity.get("descriptions") or {}
    en_desc = (descs.get("en") or {}).get("value")
    return en_desc.strip().lower() if isinstance(en_desc, str) else ""


def _score_wikidata_entity(
    entity: dict,
    search_idx: int,
    company_name: str,
    curated_domain_clean: Optional[str],
) -> float:
    claims = entity.get("claims") or {}
    p154 = _extract_preferred_string_claim(claims, "P154")
    p856 = _extract_preferred_string_claim(claims, "P856")
    p31 = _extract_p31_qids(claims)
    label = _get_entity_label(entity, "")
    desc = _get_entity_description(entity)

    score = max(0, 8 - search_idx) * 1.5
    if p154:
        score += 40.0
    if p856:
        score += 25.0
        if curated_domain_clean and _extract_domain(p856) == curated_domain_clean:
            score += 10.0

    if p31 & _ORG_QIDS:
        score += 20.0
    if p31 & _NON_ORG_QIDS:
        score -= 50.0

    if any(kw in desc for kw in _ORG_DESC_KEYWORDS):
        score += 15.0
    if any(kw in desc for kw in _NON_ORG_DESC_KEYWORDS):
        score -= 35.0

    target = company_name.strip().lower()
    label_low = label.lower()
    if target and label_low == target:
        score += 12.0
    elif target and target in label_low:
        score += 5.0

    return score


# Query Wikidata for QID, P154 logo filename, P856 domain, and label; never raises on HTTP/timeout errors.
def resolve_company_metadata(
    company_name: str,
    *,
    curated_domain: Optional[str] = None,
    curated_qid: Optional[str] = None,
    timeout: float = 6.0,
) -> dict:
    clean_name = (company_name or "").strip()
    slug = _alnum_slug(clean_name)
    fallback_domain = f"{slug}.com" if slug else None
    curated_domain_clean = _extract_domain(curated_domain)
    result = {
        "qid": curated_qid.strip() if curated_qid and curated_qid.strip() else None,
        "wikimedia_logo_file": None,
        "domain": curated_domain_clean or fallback_domain,
        "label": clean_name,
    }

    if not clean_name and not result["qid"]:
        return result

    deadline = time.monotonic() + max(0.2, float(timeout))
    try:
        candidate_qids: list[str] = []
        search_labels: dict[str, str] = {}

        if result["qid"]:
            candidate_qids = [result["qid"]]
        else:
            rem = _remaining(deadline)
            if rem <= 0.1:
                return result
            search_resp = requests.get(
                _WIKIDATA_API,
                params={
                    "action": "wbsearchentities",
                    "search": clean_name,
                    "language": "en",
                    "uselang": "en",
                    "type": "item",
                    "limit": 8,
                    "format": "json",
                },
                headers=_headers(),
                timeout=rem,
            )
            if search_resp.status_code != 200:
                return result
            search_items = (search_resp.json() or {}).get("search") or []
            for item in search_items:
                qid = item.get("id")
                if isinstance(qid, str) and qid:
                    candidate_qids.append(qid)
                    if isinstance(item.get("label"), str):
                        search_labels[qid] = item["label"]

        if not candidate_qids:
            return result

        rem = _remaining(deadline)
        if rem <= 0.1:
            return result

        entities_resp = requests.get(
            _WIKIDATA_API,
            params={
                "action": "wbgetentities",
                "ids": "|".join(candidate_qids),
                "props": "claims|labels|descriptions",
                "languages": "en",
                "format": "json",
            },
            headers=_headers(),
            timeout=rem,
        )
        if entities_resp.status_code != 200:
            return result

        entities = (entities_resp.json() or {}).get("entities") or {}
        best_qid: Optional[str] = None
        best_entity: Optional[dict] = None
        best_score = float("-inf")

        for idx, qid in enumerate(candidate_qids):
            entity = entities.get(qid)
            if not isinstance(entity, dict) or "missing" in entity:
                continue
            score = _score_wikidata_entity(entity, idx, clean_name, curated_domain_clean)
            if score > best_score:
                best_score = score
                best_qid = qid
                best_entity = entity

        if best_entity is not None and best_qid is not None:
            claims = best_entity.get("claims") or {}
            p154 = _extract_preferred_string_claim(claims, "P154")
            p856 = _extract_preferred_string_claim(claims, "P856")
            p856_domain = _extract_domain(p856)
            label = _get_entity_label(best_entity, search_labels.get(best_qid, clean_name))

            result["qid"] = best_qid
            result["wikimedia_logo_file"] = p154
            result["domain"] = curated_domain_clean or p856_domain or fallback_domain
            result["label"] = label
    except Exception:
        return result

    return result


# ---------- Logo.dev source ----------


# Fetch transparent PNG logo from Logo.dev; returns None if token is missing or request fails.
def fetch_logo_dev(
    domain: str,
    *,
    token: Optional[str] = None,
    timeout: float = 6.0,
) -> Optional[LogoCandidate]:
    resolved_token = (token if token is not None else os.getenv("LOGO_DEV_TOKEN", "")).strip()
    if not resolved_token:
        return None
    clean_domain = _extract_domain(domain)
    if not clean_domain:
        return None

    url = (
        f"https://img.logo.dev/{quote(clean_domain, safe='.-')}"
        f"?token={quote(resolved_token, safe='')}&format=png&size=512&fallback=404"
    )
    try:
        resp = requests.get(url, headers=_headers(), timeout=max(0.2, float(timeout)))
        content_type = (resp.headers.get("Content-Type") or "").lower()
        if resp.status_code != 200 or not content_type.startswith("image/") or not resp.content:
            return None
        return LogoCandidate(
            source="logo.dev",
            raw_bytes=resp.content,
            url=url,
            domain=clean_domain,
            remove_bg_hint=True,
        )
    except Exception:
        return None


# ---------- Wikimedia Commons source ----------


def _fetch_commons_imageinfo(
    titles: list[str],
    timeout: float,
) -> dict[str, dict]:
    if not titles or timeout <= 0.1:
        return {}
    resp = requests.get(
        _COMMONS_API,
        params={
            "action": "query",
            "titles": "|".join(titles),
            "prop": "imageinfo",
            "iiprop": "url|mime",
            "iiurlwidth": 512,
            "format": "json",
        },
        headers=_headers(),
        timeout=timeout,
    )
    if resp.status_code != 200:
        return {}
    query = (resp.json() or {}).get("query") or {}
    norm_map: dict[str, str] = {}
    for item in query.get("normalized") or []:
        if isinstance(item, dict) and item.get("from") and item.get("to"):
            norm_map[item["from"]] = item["to"]

    pages_by_title: dict[str, dict] = {}
    for page in (query.get("pages") or {}).values():
        if isinstance(page, dict) and page.get("title"):
            pages_by_title[page["title"]] = page

    resolved: dict[str, dict] = {}
    for raw_title in titles:
        canonical = norm_map.get(raw_title, raw_title)
        page = pages_by_title.get(canonical) or pages_by_title.get(raw_title.replace("_", " "))
        if page and page.get("imageinfo"):
            resolved[raw_title] = page["imageinfo"][0]
    return resolved


def _download_commons_imageinfo(
    info: dict,
    deadline: float,
) -> Optional[LogoCandidate]:
    mime = (info.get("mime") or "").lower()
    thumburl = info.get("thumburl")
    orig_url = info.get("url")

    # prefer rasterized thumburl; only fall back to orig_url for non-svg raster formats
    if isinstance(thumburl, str) and thumburl.strip():
        chosen_url = thumburl.strip()
    elif isinstance(orig_url, str) and orig_url.strip() and mime in ("image/png", "image/webp", "image/jpeg"):
        chosen_url = orig_url.strip()
    else:
        return None

    rem = _remaining(deadline)
    if rem <= 0.1:
        return None

    img_resp = requests.get(chosen_url, headers=_headers(), timeout=rem)
    content_type = (img_resp.headers.get("Content-Type") or "").lower()
    if img_resp.status_code != 200 or not content_type.startswith("image/") or not img_resp.content:
        return None
    if _is_svg_response(content_type, img_resp.content):
        return None

    return LogoCandidate(
        source="wikimedia",
        raw_bytes=img_resp.content,
        url=chosen_url,
        domain=None,
        remove_bg_hint=True,
    )


def _score_commons_title(title: str, idx: int, company_name: str) -> float:
    low = title.lower()
    score = float(5 - idx)
    if low.endswith(".svg"):
        score += 22.0
    elif low.endswith(".png"):
        score += 20.0
    elif low.endswith(".webp"):
        score += 5.0
    else:
        score -= 10.0

    title_slug = _alnum_slug(title)
    brand_slug = _alnum_slug(company_name)
    tokens = [tok for tok in re.findall(r"[a-z0-9]+", company_name.lower()) if len(tok) >= 2]
    if brand_slug and brand_slug in title_slug:
        score += 25.0
    elif tokens and any(tok in low for tok in tokens):
        score += 15.0

    if any(word in low for word in ("logo", "wordmark", "icon")):
        score += 10.0
    if any(bad in low for bad in ("building", "headquarters", "office", "store", "flag", "map")):
        score -= 20.0
    return score


# Fetch a rasterized logo from Wikimedia Commons via filename or Commons file search; returns None on failure.
def fetch_wikimedia_logo(
    logo_filename: Optional[str],
    company_name: str,
    *,
    timeout: float = 8.0,
) -> Optional[LogoCandidate]:
    deadline = time.monotonic() + max(0.2, float(timeout))
    clean_name = (company_name or "").strip()

    try:
        if logo_filename and logo_filename.strip():
            bare_name = re.sub(r"^(?:file|image):", "", logo_filename.strip(), flags=re.IGNORECASE)
            file_title = f"File:{bare_name}"
            info_map = _fetch_commons_imageinfo([file_title], _remaining(deadline))
            info = info_map.get(file_title)
            if info:
                cand = _download_commons_imageinfo(info, deadline)
                if cand is not None:
                    return cand

        if not clean_name or _remaining(deadline) <= 0.3:
            return None

        search_resp = requests.get(
            _COMMONS_API,
            params={
                "action": "query",
                "list": "search",
                "srnamespace": 6,
                "srsearch": f'"{clean_name}" logo',
                "srlimit": 5,
                "format": "json",
            },
            headers=_headers(),
            timeout=_remaining(deadline),
        )
        if search_resp.status_code != 200:
            return None

        hits = ((search_resp.json() or {}).get("query") or {}).get("search") or []
        if not hits and _remaining(deadline) > 0.5:
            # retry unquoted search when exact phrase yields no commons hits
            retry_resp = requests.get(
                _COMMONS_API,
                params={
                    "action": "query",
                    "list": "search",
                    "srnamespace": 6,
                    "srsearch": f"{clean_name} logo",
                    "srlimit": 5,
                    "format": "json",
                },
                headers=_headers(),
                timeout=_remaining(deadline),
            )
            if retry_resp.status_code == 200:
                hits = ((retry_resp.json() or {}).get("query") or {}).get("search") or []

        ranked_titles = [
            hit["title"]
            for idx, hit in sorted(
                enumerate(hits),
                key=lambda pair: _score_commons_title(pair[1].get("title", ""), pair[0], clean_name),
                reverse=True,
            )
            if isinstance(hit, dict) and isinstance(hit.get("title"), str) and hit["title"]
        ]
        if not ranked_titles:
            return None

        info_map = _fetch_commons_imageinfo(ranked_titles, _remaining(deadline))
        for title in ranked_titles:
            info = info_map.get(title)
            if not info:
                continue
            cand = _download_commons_imageinfo(info, deadline)
            if cand is not None:
                return cand
    except Exception:
        return None

    return None


# ---------- HD Favicon source ----------


class _IconLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag.lower() != "link":
            return
        attr_map = {k.lower(): (v or "") for k, v in attrs if k}
        if attr_map.get("rel") and attr_map.get("href"):
            self.links.append(attr_map)


def _parse_max_icon_size(sizes_attr: str) -> int:
    best = 0
    for match in re.findall(r"(\d+)\s*x\s*(\d+)", sizes_attr.lower()):
        best = max(best, int(match[0]), int(match[1]))
    return best


def _extract_html_icon_urls(html_text: str, base_url: str) -> list[str]:
    parser = _IconLinkParser()
    parser.feed(html_text)
    scored: list[tuple[int, str]] = []

    for link in parser.links:
        rel_tokens = set(link.get("rel", "").lower().split())
        href = link.get("href", "").strip()
        if not href or href.startswith(("data:", "javascript:", "#")):
            continue
        mime = link.get("type", "").lower()
        path_low = urlparse(href).path.lower()
        if "svg" in mime or path_low.endswith(".svg"):
            continue

        is_apple = "apple-touch-icon" in rel_tokens or "apple-touch-icon-precomposed" in rel_tokens
        is_icon = "icon" in rel_tokens
        if not is_apple and not is_icon:
            continue

        size_hint = _parse_max_icon_size(link.get("sizes", ""))
        if 0 < size_hint < 64:
            continue

        score = 1000 if is_apple else 500
        if "png" in mime or path_low.endswith(".png"):
            score += 200
        score += size_hint if size_hint > 0 else (180 if is_apple else 0)
        scored.append((score, urljoin(base_url, href)))

    scored.sort(key=lambda item: item[0], reverse=True)
    seen: set[str] = set()
    ordered: list[str] = []
    for _, url in scored:
        if url not in seen:
            seen.add(url)
            ordered.append(url)
    return ordered


def _download_valid_icon(url: str, domain: str, timeout: float) -> Optional[LogoCandidate]:
    if timeout <= 0.1:
        return None
    resp = requests.get(url, headers=_headers(), timeout=timeout)
    content_type = (resp.headers.get("Content-Type") or "").lower()
    if resp.status_code != 200 or not resp.content:
        return None
    if content_type and not content_type.startswith("image/"):
        return None
    if _is_svg_response(content_type, resp.content):
        return None

    with Image.open(io.BytesIO(resp.content)) as img:
        width, height = img.size
    if max(width, height) < 64:
        return None

    return LogoCandidate(
        source="favicon",
        raw_bytes=resp.content,
        url=url,
        domain=domain,
        remove_bg_hint=True,
    )


# Fetch an icon >= 64px from homepage link tags, Google S2, or DuckDuckGo; returns None if none qualify.
def fetch_hd_favicon(
    domain: str,
    *,
    timeout: float = 6.0,
) -> Optional[LogoCandidate]:
    clean_domain = _extract_domain(domain)
    if not clean_domain:
        return None

    deadline = time.monotonic() + max(0.2, float(timeout))
    homepage_url = f"https://{clean_domain}/"

    # 1. homepage html <link> tags (reading <= 64 kb)
    try:
        rem = _remaining(deadline)
        if rem > 0.2:
            with requests.get(
                homepage_url,
                headers=_headers({"Accept": "text/html,*/*"}),
                timeout=min(rem, 3.0),
                stream=True,
            ) as resp:
                if resp.status_code == 200 and "html" in (resp.headers.get("Content-Type") or "").lower():
                    chunks: list[bytes] = []
                    total = 0
                    for chunk in resp.iter_content(chunk_size=8192):
                        if not chunk:
                            continue
                        remaining_bytes = _HTML_MAX_BYTES - total
                        if remaining_bytes <= 0:
                            break
                        chunks.append(chunk[:remaining_bytes])
                        total += len(chunks[-1])
                        if total >= _HTML_MAX_BYTES:
                            break
                    html_text = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
                    icon_urls = _extract_html_icon_urls(html_text, resp.url or homepage_url)
                    for icon_url in icon_urls[:3]:
                        rem = _remaining(deadline)
                        if rem <= 0.1:
                            break
                        try:
                            cand = _download_valid_icon(icon_url, clean_domain, min(rem, 2.5))
                            if cand is not None:
                                return cand
                        except Exception:
                            continue
    except Exception:
        pass

    # 2. google s2 256px favicon, then duckduckgo fallback
    fallback_urls = (
        f"https://www.google.com/s2/favicons?domain={quote(clean_domain, safe='')}&sz=256",
        f"https://icons.duckduckgo.com/ip3/{quote(clean_domain, safe='')}.ico",
    )
    for fallback_url in fallback_urls:
        rem = _remaining(deadline)
        if rem <= 0.1:
            break
        try:
            cand = _download_valid_icon(fallback_url, clean_domain, rem)
            if cand is not None:
                return cand
        except Exception:
            continue

    return None


# ---------- Waterfall orchestrator ----------


# Resolve metadata once and return a lazy candidate iterator within the shared total_timeout deadline.
def fetch_logo_candidates(
    company_name: str,
    *,
    curated_domain: Optional[str] = None,
    curated_qid: Optional[str] = None,
    token: Optional[str] = None,
    total_timeout: float = 15.0,
) -> tuple[Iterator[LogoCandidate], dict]:
    deadline = time.monotonic() + max(0.2, float(total_timeout))
    meta_timeout = min(6.0, max(0.5, _remaining(deadline) * 0.45))
    metadata = resolve_company_metadata(
        company_name,
        curated_domain=curated_domain,
        curated_qid=curated_qid,
        timeout=meta_timeout,
    )

    def _waterfall() -> Iterator[LogoCandidate]:
        resolved_token = (token if token is not None else os.getenv("LOGO_DEV_TOKEN", "")).strip()
        domain = metadata.get("domain")
        logo_file = metadata.get("wikimedia_logo_file")
        search_name = (company_name or "").strip() or metadata.get("label") or ""

        if resolved_token and domain:
            rem = _remaining(deadline)
            if rem > 0.2:
                cand = fetch_logo_dev(domain, token=resolved_token, timeout=min(6.0, rem))
                if cand is not None:
                    yield cand

        rem = _remaining(deadline)
        if rem > 0.2 and (logo_file or search_name):
            cand = fetch_wikimedia_logo(logo_file, search_name, timeout=min(8.0, rem))
            if cand is not None:
                if cand.domain is None:
                    cand.domain = domain
                yield cand

        if domain:
            rem = _remaining(deadline)
            if rem > 0.2:
                cand = fetch_hd_favicon(domain, timeout=min(6.0, rem))
                if cand is not None:
                    yield cand

    return _waterfall(), metadata
