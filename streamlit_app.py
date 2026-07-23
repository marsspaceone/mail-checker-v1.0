import csv
import html
import io
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup


st.set_page_config(
    page_title="Mail Checker",
    page_icon="✉️",
    layout="wide",
    initial_sidebar_state="collapsed",
)


MAX_EMAILS = 4
MAX_PAGES_PER_SITE = 8
MAX_WORKERS = 6

REQUEST_TIMEOUT = 10
HUNTER_TIMEOUT = 15

HUNTER_DOMAIN_SEARCH_URL = "https://api.hunter.io/v2/domain-search"
HUNTER_USAGE_URL = "https://api.hunter.io/v2/usage"


COMMON_CONTACT_PATHS = (
    "/advertise",
    "/advertising",
    "/advertise-with-us",
    "/advertise-with-us/",
    "/media-kit",
    "/media-kit/",
    "/mediakit",
    "/partnerships",
    "/partnership",
    "/partners",
    "/sponsorship",
    "/sponsor",
    "/contact",
    "/contact-us",
    "/about",
    "/about-us",
    "/team",
    "/editorial",
    "/press",
    "/write-for-us",
    "/contribute",
)


CONTACT_PAGE_KEYWORDS = {
    "advertise": 140,
    "advertising": 140,
    "advertise-with-us": 140,
    "advertise with us": 140,
    "advertisement": 134,
    "media-kit": 132,
    "media kit": 132,
    "mediakit": 132,
    "ad-sales": 130,
    "ad sales": 130,
    "partnership": 122,
    "partnerships": 122,
    "partner-with-us": 122,
    "partner with us": 122,
    "sponsorship": 118,
    "sponsor": 114,
    "collaboration": 110,
    "collaborate": 110,
    "marketing": 104,
    "business": 100,
    "editorial": 96,
    "media": 94,
    "press": 92,
    "write-for-us": 90,
    "write for us": 90,
    "contribute": 86,
    "contributors": 86,
    "guest-post": 84,
    "guest post": 84,
    "contact": 76,
    "contact-us": 76,
    "contact us": 76,
    "about": 50,
    "about-us": 50,
    "about us": 50,
    "team": 46,
}


EMAIL_PREFIX_PRIORITY = {
    "advertising": 500,
    "advertise": 498,
    "ads": 496,
    "ad-sales": 494,
    "adsales": 494,
    "adverts": 492,
    "media-sales": 488,
    "mediasales": 488,
    "partnerships": 475,
    "partnership": 473,
    "partners": 470,
    "sponsorship": 468,
    "sponsor": 465,
    "collaborations": 460,
    "collaboration": 458,
    "marketing": 445,
    "business": 438,
    "businessdevelopment": 436,
    "bizdev": 434,
    "commercial": 432,
    "sales": 430,
    "media": 415,
    "editorial": 408,
    "editor": 405,
    "press": 400,
    "pr": 395,
    "content": 385,
    "outreach": 380,
    "hello": 270,
    "contact": 265,
    "info": 250,
    "admin": 150,
    "support": 70,
}


BLOCKED_PREFIXES = {
    "noreply",
    "no-reply",
    "do-not-reply",
    "donotreply",
    "mailer-daemon",
    "postmaster",
    "abuse",
    "privacy",
    "legal",
    "security",
    "unsubscribe",
    "notification",
    "notifications",
    "careers",
    "career",
    "jobs",
    "job",
    "billing",
    "accounts",
    "accounting",
    "webmaster",
}


BLOCKED_DOMAINS = {
    "example.com",
    "example.org",
    "example.net",
    "sentry.io",
    "schema.org",
    "wixpress.com",
    "cloudflare.com",
    "google.com",
    "facebook.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "linkedin.com",
    "wordpress.com",
}


EMAIL_REGEX = re.compile(
    r"(?<![A-Za-z0-9._%+-])"
    r"([A-Za-z0-9._%+-]{1,64}"
    r"@[A-Za-z0-9.-]+\.[A-Za-z]{2,24})"
    r"(?![A-Za-z0-9._%+-])",
    re.IGNORECASE,
)


OBFUSCATED_EMAIL_REGEX = re.compile(
    r"([A-Za-z0-9._%+-]{1,64})"
    r"\s*(?:\[at\]|\(at\)|\sat\s)\s*"
    r"([A-Za-z0-9.-]+)"
    r"\s*(?:\[dot\]|\(dot\)|\sdot\s)\s*"
    r"([A-Za-z]{2,24})",
    re.IGNORECASE,
)


CUSTOM_CSS = """
<style>
    .stApp {
        background: #f4f6f7;
        color: #26343a;
    }

    .block-container {
        max-width: 1500px;
        padding-top: 1.5rem;
        padding-bottom: 3rem;
    }

    h1 {
        color: #243238;
        font-size: 2.2rem !important;
        font-weight: 730 !important;
        letter-spacing: -0.03em;
        margin-bottom: 0.15rem !important;
    }

    h2, h3 {
        color: #304249;
    }

    .app-subtitle {
        color: #66777d;
        font-size: 1rem;
        margin-bottom: 1.35rem;
    }

    .info-card {
        background: #ffffff;
        border: 1px solid #dbe3e5;
        border-radius: 14px;
        padding: 16px 18px;
        margin-bottom: 18px;
        box-shadow: 0 3px 12px rgba(29, 52, 61, 0.04);
    }

    .hunter-card {
        background: #eef3f1;
        border: 1px solid #d0ded9;
        border-radius: 14px;
        padding: 14px 16px;
        margin: 10px 0 16px;
    }

    .priority-label {
        display: inline-block;
        background: #e7efed;
        color: #35534d;
        border-radius: 999px;
        padding: 5px 10px;
        margin: 3px 5px 3px 0;
        font-size: 0.86rem;
        font-weight: 600;
    }

    div[data-testid="stTextArea"] textarea {
        background: #ffffff;
        border: 1px solid #cad6d8;
        border-radius: 12px;
        color: #253238;
        min-height: 220px;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        font-size: 0.95rem;
        line-height: 1.5;
    }

    div[data-testid="stTextArea"] textarea:focus {
        border-color: #789a94;
        box-shadow: 0 0 0 1px #789a94;
    }

    div[data-testid="stButton"] button {
        min-height: 44px;
        border-radius: 10px;
        font-weight: 650;
        border: 1px solid #547a73;
        background: #547a73;
        color: white;
    }

    div[data-testid="stButton"] button:hover {
        border-color: #466961;
        background: #466961;
        color: white;
    }

    div[data-testid="stDownloadButton"] button {
        min-height: 42px;
        border-radius: 10px;
        border: 1px solid #9badaf;
        background: #ffffff;
        color: #31464b;
        font-weight: 600;
    }

    div[data-testid="stDataFrame"] {
        background: #ffffff;
        border: 1px solid #dce4e6;
        border-radius: 12px;
        overflow: hidden;
    }

    .result-summary {
        background: #ffffff;
        border: 1px solid #dce4e6;
        border-radius: 12px;
        padding: 14px 16px;
        margin: 14px 0;
    }

    .status-good {
        color: #396c58;
        font-weight: 700;
    }

    .status-empty {
        color: #8a6760;
        font-weight: 700;
    }

    .status-hunter {
        color: #486d75;
        font-weight: 700;
    }

    footer {
        visibility: hidden;
    }
</style>
"""


@dataclass
class EmailCandidate:
    email: str
    source_url: str
    score: int
    email_type: str
    discovery_method: str


@dataclass
class SearchResult:
    url: str
    domain: str
    status: str

    best_email: str
    best_email_type: str
    best_email_source: str
    best_email_method: str

    email_2: str
    email_2_type: str
    email_2_source: str
    email_2_method: str

    email_3: str
    email_3_type: str
    email_3_source: str
    email_3_method: str

    email_4: str
    email_4_type: str
    email_4_source: str
    email_4_method: str

    linkedin: str
    contact_page: str
    advertising_page: str

    pages_checked: int

    hunter_used: str
    hunter_status: str
    hunter_credit_change: int

    result: str


@dataclass
class HunterUsage:
    connected: bool
    remaining: float | None
    used: float | None
    limit: float | None
    message: str


class HunterClient:
    def __init__(self, api_key: str):
        self.api_key = api_key.strip()
        self.session = requests.Session()

        self.session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": "MailChecker/2.1",
            }
        )

    def get_usage(self) -> HunterUsage:
        if not self.api_key:
            return HunterUsage(
                connected=False,
                remaining=None,
                used=None,
                limit=None,
                message="API-ключ не подключён",
            )

        try:
            response = self.session.get(
                HUNTER_USAGE_URL,
                params={"api_key": self.api_key},
                timeout=HUNTER_TIMEOUT,
            )

            if response.status_code == 401:
                return HunterUsage(
                    connected=False,
                    remaining=None,
                    used=None,
                    limit=None,
                    message="Hunter отклонил API-ключ",
                )

            if response.status_code != 200:
                return HunterUsage(
                    connected=False,
                    remaining=None,
                    used=None,
                    limit=None,
                    message=f"Ошибка Hunter Usage: HTTP {response.status_code}",
                )

            payload = response.json()
            requests_data = payload.get("data", {}).get("requests", {})

            credit_data = requests_data.get("credits", {})

            if credit_data:
                remaining = self.to_number(
                    credit_data.get("remaining")
                )
                used = self.to_number(
                    credit_data.get("used")
                )
                limit = self.to_number(
                    credit_data.get("available")
                )

                if limit is None:
                    limit = self.to_number(
                        credit_data.get("limit")
                    )

                return HunterUsage(
                    connected=True,
                    remaining=remaining,
                    used=used,
                    limit=limit,
                    message="Hunter API подключён",
                )

            searches = requests_data.get("searches", {})

            remaining = self.to_number(
                searches.get("available")
            )

            if remaining is None:
                remaining = self.to_number(
                    searches.get("remaining")
                )

            used = self.to_number(
                searches.get("used")
            )
            limit = self.to_number(
                searches.get("available")
            )

            if limit is not None and used is not None:
                limit = limit + used

            return HunterUsage(
                connected=True,
                remaining=remaining,
                used=used,
                limit=limit,
                message="Hunter API подключён",
            )

        except requests.Timeout:
            return HunterUsage(
                connected=False,
                remaining=None,
                used=None,
                limit=None,
                message="Hunter не ответил вовремя",
            )

        except (
            requests.RequestException,
            ValueError,
            TypeError,
        ):
            return HunterUsage(
                connected=False,
                remaining=None,
                used=None,
                limit=None,
                message="Не удалось получить лимиты Hunter",
            )

    def domain_search(
        self,
        domain: str,
    ) -> tuple[list[EmailCandidate], str]:
        if not self.api_key:
            return [], "API-ключ отсутствует"

        if not domain:
            return [], "Домен отсутствует"

        try:
            response = self.session.get(
                HUNTER_DOMAIN_SEARCH_URL,
                params={
                    "domain": domain,
                    "api_key": self.api_key,
                    "limit": 1,
                },
                timeout=HUNTER_TIMEOUT,
            )

            if response.status_code == 401:
                return [], "Неверный Hunter API-ключ"

            if response.status_code == 429:
                return [], "Лимит Hunter исчерпан"

            if response.status_code != 200:
                return [], f"Hunter HTTP {response.status_code}"

            payload = response.json()
            emails = payload.get("data", {}).get("emails", [])

            if not emails:
                return [], "Hunter ничего не нашёл"

            candidates: list[EmailCandidate] = []

            for item in emails[:1]:
                email_address = str(
                    item.get("value", "")
                ).strip()

                if not email_address:
                    continue

                confidence = self.to_int(
                    item.get("confidence")
                )

                email_kind = str(
                    item.get("type") or ""
                ).strip()

                sources = item.get("sources") or []
                source_url = ""

                if sources:
                    first_source = sources[0] or {}

                    source_url = str(
                        first_source.get("uri")
                        or first_source.get("domain")
                        or ""
                    )

                if not source_url:
                    source_url = (
                        f"Hunter Domain Search: {domain}"
                    )

                local_part = email_address.split(
                    "@",
                    1,
                )[0].lower()

                prefix_score = get_prefix_score(
                    local_part
                )

                if prefix_score:
                    email_type = describe_email_type(
                        local_part
                    )
                else:
                    email_type = "Hunter API"

                source_score = 200 + min(
                    confidence,
                    100,
                )

                total_score = (
                    source_score + prefix_score
                )

                candidates.append(
                    EmailCandidate(
                        email=email_address.lower(),
                        source_url=source_url,
                        score=total_score,
                        email_type=(
                            f"{email_type} · "
                            f"confidence {confidence}%"
                            if confidence
                            else email_type
                        ),
                        discovery_method=(
                            "Hunter API"
                            + (
                                f" · {email_kind}"
                                if email_kind
                                else ""
                            )
                        ),
                    )
                )

            if not candidates:
                return [], (
                    "Hunter не вернул подходящий email"
                )

            return candidates, "Hunter нашёл email"

        except requests.Timeout:
            return [], "Hunter не ответил вовремя"

        except (
            requests.RequestException,
            ValueError,
            TypeError,
        ):
            return [], "Ошибка обращения к Hunter"

    @staticmethod
    def to_number(value: Any) -> float | None:
        try:
            if value is None:
                return None

            return float(value)

        except (TypeError, ValueError):
            return None

    @staticmethod
    def to_int(value: Any) -> int:
        try:
            return int(value or 0)

        except (TypeError, ValueError):
            return 0


class MailFinder:
    def __init__(self):
        self.session = requests.Session()

        self.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 "
                    "(Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 "
                    "(KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept": (
                    "text/html,application/xhtml+xml,"
                    "application/xml;q=0.9,"
                    "image/avif,image/webp,*/*;q=0.8"
                ),
                "Accept-Language": "en-US,en;q=0.9",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
            }
        )

    def search_local(
        self,
        input_url: str,
    ) -> SearchResult:
        normalized_url = normalize_url(
            input_url
        )

        if not normalized_url:
            return empty_result(
                input_url,
                "Некорректный URL",
            )

        homepage = get_homepage(
            normalized_url
        )

        site_domain = clean_domain(
            urlparse(homepage).netloc
        )

        pages_to_check: list[str] = []
        fetched_pages: dict[str, dict] = {}
        discovered_pages: dict[str, int] = {}
        all_candidates: dict[
            str,
            EmailCandidate,
        ] = {}

        linkedin_urls: set[str] = set()

        initial_data = self.fetch_page(
            normalized_url
        )

        fetched_pages[normalized_url] = (
            initial_data
        )

        pages_to_check.append(
            normalized_url
        )

        main_status = str(
            initial_data.get("status")
            or "Нет ответа"
        )

        if initial_data["ok"]:
            self.inspect_page_links(
                soup=initial_data["soup"],
                current_url=initial_data["final_url"],
                homepage=homepage,
                page_candidates=discovered_pages,
                linkedin_urls=linkedin_urls,
            )

        if homepage not in pages_to_check:
            homepage_data = self.fetch_page(
                homepage
            )

            fetched_pages[homepage] = (
                homepage_data
            )

            pages_to_check.append(
                homepage
            )

            if homepage_data["ok"]:
                self.inspect_page_links(
                    soup=homepage_data["soup"],
                    current_url=homepage_data["final_url"],
                    homepage=homepage,
                    page_candidates=discovered_pages,
                    linkedin_urls=linkedin_urls,
                )

        self.add_common_contact_paths(
            homepage=homepage,
            candidates=discovered_pages,
        )

        for contact_url, _score in sorted(
            discovered_pages.items(),
            key=lambda item: item[1],
            reverse=True,
        ):
            if contact_url not in pages_to_check:
                pages_to_check.append(
                    contact_url
                )

            if (
                len(pages_to_check)
                >= MAX_PAGES_PER_SITE
            ):
                break

        pages_checked = 0
        working_pages: list[str] = []

        for page_url in pages_to_check:
            page_data = fetched_pages.get(
                page_url
            )

            if page_data is None:
                page_data = self.fetch_page(
                    page_url
                )

            if not page_data["ok"]:
                continue

            pages_checked += 1

            final_url = page_data["final_url"]
            working_pages.append(final_url)

            self.inspect_page_links(
                soup=page_data["soup"],
                current_url=final_url,
                homepage=homepage,
                page_candidates=discovered_pages,
                linkedin_urls=linkedin_urls,
            )

            page_candidates = self.extract_emails(
                page_html=page_data["html"],
                soup=page_data["soup"],
                source_url=final_url,
                homepage=homepage,
            )

            merge_candidates(
                all_candidates,
                page_candidates,
            )

        ranked = rank_candidates(
            all_candidates,
            site_domain,
        )

        contact_page = choose_best_page(
            working_pages,
            ("contact", "about"),
        )

        advertising_page = choose_best_page(
            working_pages,
            (
                "advertis",
                "media-kit",
                "mediakit",
                "partnership",
                "sponsor",
            ),
        )

        linkedin = choose_linkedin(
            linkedin_urls
        )

        return build_search_result(
            input_url=input_url,
            domain=site_domain,
            status=main_status,
            ranked=ranked,
            linkedin=linkedin,
            contact_page=contact_page,
            advertising_page=advertising_page,
            pages_checked=pages_checked,
        )

    def fetch_page(self, url: str) -> dict:
        try:
            response = self.session.get(
                url,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=True,
            )

            content_type = response.headers.get(
                "Content-Type",
                "",
            ).lower()

            if response.status_code >= 400:
                return {
                    "ok": False,
                    "status": response.status_code,
                    "html": "",
                    "soup": None,
                    "final_url": response.url,
                }

            if (
                "text/html" not in content_type
                and "application/xhtml"
                not in content_type
            ):
                return {
                    "ok": False,
                    "status": response.status_code,
                    "html": "",
                    "soup": None,
                    "final_url": response.url,
                }

            response.encoding = (
                response.apparent_encoding
                or response.encoding
                or "utf-8"
            )

            page_html = response.text

            return {
                "ok": True,
                "status": response.status_code,
                "html": page_html,
                "soup": BeautifulSoup(
                    page_html,
                    "html.parser",
                ),
                "final_url": response.url,
            }

        except requests.Timeout:
            return {
                "ok": False,
                "status": "Timeout",
                "html": "",
                "soup": None,
                "final_url": url,
            }

        except requests.RequestException:
            return {
                "ok": False,
                "status": "Ошибка",
                "html": "",
                "soup": None,
                "final_url": url,
            }

    def inspect_page_links(
        self,
        soup: BeautifulSoup,
        current_url: str,
        homepage: str,
        page_candidates: dict[str, int],
        linkedin_urls: set[str],
    ) -> None:
        if soup is None:
            return

        homepage_domain = clean_domain(
            urlparse(homepage).netloc
        )

        for link in soup.find_all(
            "a",
            href=True,
        ):
            href = html.unescape(
                link.get("href", "")
            ).strip()

            if not href:
                continue

            absolute_url = urljoin(
                current_url,
                href,
            )

            parsed = urlparse(
                absolute_url
            )

            link_domain = clean_domain(
                parsed.netloc
            )

            if is_linkedin_url(
                absolute_url
            ):
                linkedin_urls.add(
                    clean_external_url(
                        absolute_url
                    )
                )
                continue

            if href.startswith(
                (
                    "mailto:",
                    "tel:",
                    "javascript:",
                    "#",
                )
            ):
                continue

            if parsed.scheme not in {
                "http",
                "https",
            }:
                continue

            if link_domain != homepage_domain:
                continue

            link_text = " ".join(
                link.get_text(
                    " ",
                    strip=True,
                )
                .lower()
                .split()
            )

            searchable = (
                f"{link_text} "
                f"{parsed.path.lower().replace('_', '-')} "
                f"{parsed.query.lower()}"
            )

            score = contact_page_score(
                searchable
            )

            if score <= 0:
                continue

            cleaned_url = clean_page_url(
                absolute_url
            )

            previous_score = (
                page_candidates.get(
                    cleaned_url,
                    0,
                )
            )

            if score > previous_score:
                page_candidates[
                    cleaned_url
                ] = score

    @staticmethod
    def add_common_contact_paths(
        homepage: str,
        candidates: dict[str, int],
    ) -> None:
        for index, path in enumerate(
            COMMON_CONTACT_PATHS
        ):
            url = urljoin(
                homepage,
                path,
            )

            score = 90 - index
            previous = candidates.get(
                url,
                0,
            )

            if score > previous:
                candidates[url] = score

    def extract_emails(
        self,
        page_html: str,
        soup: BeautifulSoup,
        source_url: str,
        homepage: str,
    ) -> list[EmailCandidate]:
        found: dict[
            str,
            EmailCandidate,
        ] = {}

        for anchor in soup.select(
            'a[href^="mailto:"]'
        ):
            href = html.unescape(
                anchor.get("href", "")
            ).strip()

            mailto_value = href[7:].split(
                "?"
            )[0]

            for email_address in (
                EMAIL_REGEX.findall(
                    mailto_value
                )
            ):
                save_candidate(
                    found,
                    build_local_candidate(
                        email_address=email_address,
                        source_url=source_url,
                        homepage=homepage,
                        source_score=120,
                        source_name=(
                            "Прямая mailto-ссылка"
                        ),
                        discovery_method="Сайт",
                    ),
                )

        visible_text = soup.get_text(
            " ",
            strip=True,
        )

        for email_address in (
            EMAIL_REGEX.findall(
                visible_text
            )
        ):
            save_candidate(
                found,
                build_local_candidate(
                    email_address=email_address,
                    source_url=source_url,
                    homepage=homepage,
                    source_score=90,
                    source_name="Текст страницы",
                    discovery_method="Сайт",
                ),
            )

        for email_address in (
            EMAIL_REGEX.findall(
                page_html
            )
        ):
            save_candidate(
                found,
                build_local_candidate(
                    email_address=email_address,
                    source_url=source_url,
                    homepage=homepage,
                    source_score=55,
                    source_name=(
                        "HTML-код страницы"
                    ),
                    discovery_method="HTML",
                ),
            )

        for local, domain, zone in (
            OBFUSCATED_EMAIL_REGEX.findall(
                visible_text
            )
        ):
            save_candidate(
                found,
                build_local_candidate(
                    email_address=(
                        f"{local}@{domain}.{zone}"
                    ),
                    source_url=source_url,
                    homepage=homepage,
                    source_score=100,
                    source_name="Скрытый email",
                    discovery_method="Сайт",
                ),
            )

        for element in soup.select(
            "[data-cfemail]"
        ):
            encoded = element.get(
                "data-cfemail",
                "",
            )

            decoded = (
                decode_cloudflare_email(
                    encoded
                )
            )

            if not decoded:
                continue

            save_candidate(
                found,
                build_local_candidate(
                    email_address=decoded,
                    source_url=source_url,
                    homepage=homepage,
                    source_score=115,
                    source_name=(
                        "Cloudflare email"
                    ),
                    discovery_method="Сайт",
                ),
            )

        return list(found.values())


def get_hunter_api_key() -> str:
    try:
        return str(
            st.secrets.get(
                "HUNTER_API_KEY",
                "",
            )
        ).strip()

    except Exception:
        return ""


def normalize_url(url: str) -> str:
    value = url.strip()

    if not value:
        return ""

    if not value.startswith(
        ("http://", "https://")
    ):
        value = f"https://{value}"

    parsed = urlparse(value)

    if not parsed.netloc:
        return ""

    return urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path or "/",
            "",
            parsed.query,
            "",
        )
    )


def get_homepage(url: str) -> str:
    parsed = urlparse(url)

    return urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            "/",
            "",
            "",
            "",
        )
    )


def clean_page_url(url: str) -> str:
    parsed = urlparse(url)

    return urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path or "/",
            "",
            parsed.query,
            "",
        )
    )


def clean_external_url(
    url: str,
) -> str:
    parsed = urlparse(url)

    return urlunparse(
        (
            parsed.scheme or "https",
            parsed.netloc,
            parsed.path,
            "",
            "",
            "",
        )
    )


def clean_domain(domain: str) -> str:
    value = domain.lower().split(
        ":"
    )[0]

    if value.startswith("www."):
        value = value[4:]

    return value


def clean_email(
    email_address: str,
) -> str:
    value = html.unescape(
        email_address
    )

    value = value.replace(
        "mailto:",
        "",
    )

    value = value.strip().lower()

    value = value.strip(
        " \t\r\n.,;:!?()[]{}<>\"'"
    )

    return value


def contact_page_score(
    value: str,
) -> int:
    best_score = 0

    for keyword, score in (
        CONTACT_PAGE_KEYWORDS.items()
    ):
        if keyword in value:
            best_score = max(
                best_score,
                score,
            )

    return best_score


def get_prefix_score(
    local_part: str,
) -> int:
    normalized = re.sub(
        r"[^a-z0-9-]",
        "",
        local_part.lower(),
    )

    best_score = 0

    for prefix, score in (
        EMAIL_PREFIX_PRIORITY.items()
    ):
        if (
            normalized == prefix
            or normalized.startswith(
                prefix
            )
            or prefix in normalized
        ):
            best_score = max(
                best_score,
                score,
            )

    return best_score


def describe_email_type(
    local_part: str,
) -> str:
    value = local_part.lower()

    if any(
        word in value
        for word in (
            "advertising",
            "advertise",
            "ads",
            "ad-sales",
            "adsales",
            "adverts",
        )
    ):
        return (
            "Ads / Advertising — "
            "приоритет №1"
        )

    if any(
        word in value
        for word in (
            "partnership",
            "partner",
            "sponsor",
            "collaboration",
        )
    ):
        return (
            "Partnerships / Sponsorship"
        )

    if any(
        word in value
        for word in (
            "marketing",
            "business",
            "bizdev",
            "commercial",
            "sales",
        )
    ):
        return "Marketing / Business"

    if any(
        word in value
        for word in (
            "media",
            "editorial",
            "editor",
            "press",
            "content",
            "pr",
        )
    ):
        return "Media / Editorial"

    if value in {
        "hello",
        "contact",
        "info",
    }:
        return "Общий контакт"

    return "Публичный email"


def email_matches_domain(
    email_address: str,
    site_domain: str,
) -> bool:
    try:
        email_domain = email_address.rsplit(
            "@",
            1,
        )[1].lower()

        return (
            email_domain == site_domain
            or email_domain.endswith(
                f".{site_domain}"
            )
            or site_domain.endswith(
                f".{email_domain}"
            )
        )

    except (IndexError, ValueError):
        return False


def is_blocked_email(
    local_part: str,
    email_domain: str,
) -> bool:
    if email_domain in BLOCKED_DOMAINS:
        return True

    if local_part in BLOCKED_PREFIXES:
        return True

    return any(
        local_part.startswith(prefix)
        for prefix in BLOCKED_PREFIXES
    )


def is_valid_email(
    email_address: str,
) -> bool:
    if not EMAIL_REGEX.fullmatch(
        email_address
    ):
        return False

    if len(email_address) > 254:
        return False

    local_part, domain = (
        email_address.rsplit(
            "@",
            1,
        )
    )

    if len(local_part) > 64:
        return False

    if ".." in email_address:
        return False

    if (
        domain.startswith("-")
        or domain.endswith("-")
    ):
        return False

    invalid_endings = (
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".svg",
        ".css",
        ".js",
        ".woff",
        ".woff2",
        ".ico",
        ".avif",
    )

    return not email_address.endswith(
        invalid_endings
    )


def build_local_candidate(
    email_address: str,
    source_url: str,
    homepage: str,
    source_score: int,
    source_name: str,
    discovery_method: str,
) -> EmailCandidate | None:
    email_address = clean_email(
        email_address
    )

    if not is_valid_email(
        email_address
    ):
        return None

    local_part, email_domain = (
        email_address.rsplit(
            "@",
            1,
        )
    )

    local_lower = local_part.lower()

    email_domain = clean_domain(
        email_domain
    )

    if is_blocked_email(
        local_lower,
        email_domain,
    ):
        return None

    score = source_score
    email_type = source_name

    prefix_score = get_prefix_score(
        local_lower
    )

    if prefix_score:
        score += prefix_score

        email_type = describe_email_type(
            local_lower
        )

    site_domain = clean_domain(
        urlparse(homepage).netloc
    )

    if email_matches_domain(
        email_address,
        site_domain,
    ):
        score += 90
    else:
        score -= 45

    page_score = contact_page_score(
        source_url.lower()
    )

    score += int(page_score * 0.5)

    if local_lower in {
        "info",
        "contact",
        "hello",
    }:
        score += 10

    return EmailCandidate(
        email=email_address,
        source_url=source_url,
        score=score,
        email_type=email_type,
        discovery_method=(
            discovery_method
        ),
    )


def save_candidate(
    found: dict[
        str,
        EmailCandidate,
    ],
    candidate: EmailCandidate | None,
) -> None:
    if candidate is None:
        return

    current = found.get(
        candidate.email
    )

    if (
        current is None
        or candidate.score
        > current.score
    ):
        found[candidate.email] = (
            candidate
        )


def merge_candidates(
    destination: dict[
        str,
        EmailCandidate,
    ],
    candidates: list[
        EmailCandidate
    ],
) -> None:
    for candidate in candidates:
        current = destination.get(
            candidate.email
        )

        if (
            current is None
            or candidate.score
            > current.score
        ):
            destination[
                candidate.email
            ] = candidate


def rank_candidates(
    candidates: dict[
        str,
        EmailCandidate,
    ],
    site_domain: str,
) -> list[EmailCandidate]:
    return sorted(
        candidates.values(),
        key=lambda candidate: (
            candidate.score,
            email_matches_domain(
                candidate.email,
                site_domain,
            ),
        ),
        reverse=True,
    )[:MAX_EMAILS]


def choose_best_page(
    pages: list[str],
    keywords: tuple[str, ...],
) -> str:
    for page in pages:
        page_lower = page.lower()

        if any(
            keyword in page_lower
            for keyword in keywords
        ):
            return page

    return ""


def choose_linkedin(
    linkedin_urls: set[str],
) -> str:
    if not linkedin_urls:
        return ""

    company_links = sorted(
        url
        for url in linkedin_urls
        if "/company/" in url.lower()
    )

    if company_links:
        return company_links[0]

    return sorted(
        linkedin_urls
    )[0]


def is_linkedin_url(
    url: str,
) -> bool:
    parsed = urlparse(url)
    domain = parsed.netloc.lower()

    return (
        domain == "linkedin.com"
        or domain.endswith(
            ".linkedin.com"
        )
    )


def decode_cloudflare_email(
    encoded: str,
) -> str:
    try:
        if not encoded or len(
            encoded
        ) < 4:
            return ""

        key = int(
            encoded[:2],
            16,
        )

        decoded = []

        for index in range(
            2,
            len(encoded),
            2,
        ):
            decoded.append(
                chr(
                    int(
                        encoded[
                            index:index + 2
                        ],
                        16,
                    )
                    ^ key
                )
            )

        return "".join(decoded)

    except (ValueError, TypeError):
        return ""


def build_search_result(
    input_url: str,
    domain: str,
    status: str,
    ranked: list[EmailCandidate],
    linkedin: str,
    contact_page: str,
    advertising_page: str,
    pages_checked: int,
) -> SearchResult:
    values = {
        "best_email": "",
        "best_email_type": "",
        "best_email_source": "",
        "best_email_method": "",
        "email_2": "",
        "email_2_type": "",
        "email_2_source": "",
        "email_2_method": "",
        "email_3": "",
        "email_3_type": "",
        "email_3_source": "",
        "email_3_method": "",
        "email_4": "",
        "email_4_type": "",
        "email_4_source": "",
        "email_4_method": "",
    }

    field_groups = [
        (
            "best_email",
            "best_email_type",
            "best_email_source",
            "best_email_method",
        ),
        (
            "email_2",
            "email_2_type",
            "email_2_source",
            "email_2_method",
        ),
        (
            "email_3",
            "email_3_type",
            "email_3_source",
            "email_3_method",
        ),
        (
            "email_4",
            "email_4_type",
            "email_4_source",
            "email_4_method",
        ),
    ]

    for candidate, fields in zip(
        ranked,
        field_groups,
    ):
        (
            email_field,
            type_field,
            source_field,
            method_field,
        ) = fields

        values[email_field] = (
            candidate.email
        )

        values[type_field] = (
            candidate.email_type
        )

        values[source_field] = (
            candidate.source_url
        )

        values[method_field] = (
            candidate.discovery_method
        )

    if ranked:
        result_text = (
            f"Найдено локально: "
            f"{len(ranked)}"
        )

    elif linkedin:
        values["best_email"] = (
            "Не найден"
        )

        result_text = (
            "Есть LinkedIn — "
            "можно проверить вручную"
        )

    elif contact_page:
        values["best_email"] = (
            "Не найден"
        )

        result_text = (
            "Есть контактная страница"
        )

    else:
        values["best_email"] = (
            "Не найден"
        )

        result_text = (
            "Нужен ручной поиск"
        )

    return SearchResult(
        url=input_url,
        domain=domain,
        status=status,
        linkedin=linkedin,
        contact_page=contact_page,
        advertising_page=(
            advertising_page
        ),
        pages_checked=pages_checked,
        hunter_used="Нет",
        hunter_status="Не запускался",
        hunter_credit_change=0,
        result=result_text,
        **values,
    )


def empty_result(
    url: str,
    status: str,
) -> SearchResult:
    return SearchResult(
        url=url,
        domain="",
        status=status,
        best_email="Не найден",
        best_email_type="",
        best_email_source="",
        best_email_method="",
        email_2="",
        email_2_type="",
        email_2_source="",
        email_2_method="",
        email_3="",
        email_3_type="",
        email_3_source="",
        email_3_method="",
        email_4="",
        email_4_type="",
        email_4_source="",
        email_4_method="",
        linkedin="",
        contact_page="",
        advertising_page="",
        pages_checked=0,
        hunter_used="Нет",
        hunter_status="Не запускался",
        hunter_credit_change=0,
        result="Нужен ручной поиск",
    )


def parse_urls(
    raw_text: str,
) -> list[str]:
    urls = []
    seen = set()

    for line in raw_text.splitlines():
        value = line.strip()

        if not value:
            continue

        if value not in seen:
            seen.add(value)
            urls.append(value)

    return urls


def search_local_urls(
    urls: list[str],
) -> list[SearchResult]:
    results: list[
        SearchResult
    ] = []

    progress_bar = st.progress(0)
    progress_text = st.empty()

    completed = 0
    total = len(urls)

    with ThreadPoolExecutor(
        max_workers=min(
            MAX_WORKERS,
            total,
        )
    ) as executor:
        future_map = {
            executor.submit(
                MailFinder().search_local,
                url,
            ): url
            for url in urls
        }

        for future in as_completed(
            future_map
        ):
            original_url = (
                future_map[future]
            )

            try:
                result = future.result()

            except Exception:
                result = empty_result(
                    original_url,
                    "Ошибка обработки",
                )

            results.append(result)
            completed += 1

            progress_bar.progress(
                completed / total
            )

            progress_text.markdown(
                "Бесплатный поиск: "
                f"проверено **{completed} "
                f"из {total}**"
            )

    order = {
        url: index
        for index, url in enumerate(
            urls
        )
    }

    results.sort(
        key=lambda item: order.get(
            item.url,
            999999,
        )
    )

    progress_text.empty()

    return results


def result_has_email(
    result: SearchResult,
) -> bool:
    return result.best_email not in {
        "",
        "Не найден",
    }


def apply_hunter_enhancement(
    results: list[SearchResult],
    hunter_client: HunterClient,
    maximum_enhancements: int,
) -> tuple[int, int]:
    candidates_for_hunter = [
        result
        for result in results
        if not result_has_email(
            result
        )
        and result.domain
    ]

    selected = (
        candidates_for_hunter[
            :maximum_enhancements
        ]
    )

    if not selected:
        return 0, 0

    progress_bar = st.progress(0)
    progress_text = st.empty()

    calls_made = 0
    emails_found = 0
    total = len(selected)

    for index, result in enumerate(
        selected,
        start=1,
    ):
        usage_before = (
            hunter_client.get_usage()
        )

        (
            hunter_candidates,
            hunter_message,
        ) = hunter_client.domain_search(
            result.domain
        )

        usage_after = (
            hunter_client.get_usage()
        )

        calls_made += 1
        credit_change = 0

        if (
            usage_before.remaining
            is not None
            and usage_after.remaining
            is not None
        ):
            credit_change = max(
                0,
                round(
                    usage_before.remaining
                    - usage_after.remaining
                ),
            )

        result.hunter_used = "Да"
        result.hunter_status = (
            hunter_message
        )

        result.hunter_credit_change = (
            credit_change
        )

        if hunter_candidates:
            emails_found += 1
            candidate = (
                hunter_candidates[0]
            )

            result.best_email = (
                candidate.email
            )

            result.best_email_type = (
                candidate.email_type
            )

            result.best_email_source = (
                candidate.source_url
            )

            result.best_email_method = (
                candidate.discovery_method
            )

            result.result = (
                "Найдено через "
                "усиление Hunter"
            )

        progress_bar.progress(
            index / total
        )

        progress_text.markdown(
            "Усиление Hunter: "
            f"обработано **{index} "
            f"из {total}**"
        )

    progress_text.empty()

    return calls_made, emails_found


def results_to_dataframe(
    results: list[SearchResult],
) -> pd.DataFrame:
    rows = []

    for result in results:
        rows.append(
            {
                "Адрес": result.url,
                "Приоритетный email": (
                    result.best_email
                ),
                "Тип": (
                    result.best_email_type
                ),
                "Источник": (
                    result.best_email_method
                ),
                "Email 2": result.email_2,
                "Email 3": result.email_3,
                "Email 4": result.email_4,
                "Hunter": (
                    result.hunter_used
                ),
                "Списано Hunter": (
                    result.hunter_credit_change
                ),
                "LinkedIn": (
                    result.linkedin
                ),
                "Advertising page": (
                    result.advertising_page
                ),
                "Contact page": (
                    result.contact_page
                ),
                "Статус": result.status,
                "Результат": (
                    result.result
                ),
            }
        )

    return pd.DataFrame(rows)


def results_to_csv(
    results: list[SearchResult],
) -> bytes:
    output = io.StringIO()

    fieldnames = list(
        asdict(results[0]).keys()
    )

    writer = csv.DictWriter(
        output,
        fieldnames=fieldnames,
        delimiter=";",
    )

    writer.writeheader()

    for result in results:
        writer.writerow(
            asdict(result)
        )

    return output.getvalue().encode(
        "utf-8-sig"
    )


def format_credit_number(
    value: float | None,
) -> str:
    if value is None:
        return "Неизвестно"

    if float(value).is_integer():
        return str(int(value))

    return f"{value:.1f}"


st.markdown(
    CUSTOM_CSS,
    unsafe_allow_html=True,
)

st.title("Mail Checker")

st.markdown(
    '<div class="app-subtitle">'
    "Поиск email для рекламы, аутрича "
    "и партнёрских размещений."
    "</div>",
    unsafe_allow_html=True,
)


hunter_api_key = (
    get_hunter_api_key()
)

hunter_client = HunterClient(
    hunter_api_key
)

hunter_usage = (
    hunter_client.get_usage()
)


st.markdown(
    """
    <div class="info-card">
        <strong>Как пользоваться</strong><br>
        Вставьте URL — каждый с новой строки. Сначала Mail Checker бесплатно
        проверит исходную страницу, главную, Advertising, Media Kit,
        Partnerships, Contact, About и другие подходящие разделы.
        Hunter может быть запущен только для сайтов, где обычный поиск
        не нашёл ни одного email.
        <br><br>
        <span class="priority-label">1. Ads / Advertising</span>
        <span class="priority-label">2. Partnerships</span>
        <span class="priority-label">3. Marketing / Business</span>
        <span class="priority-label">4. Media / Editorial</span>
        <span class="priority-label">5. Contact / Info</span>
    </div>
    """,
    unsafe_allow_html=True,
)


if hunter_usage.connected:
    (
        usage_col_1,
        usage_col_2,
        usage_col_3,
    ) = st.columns(3)

    with usage_col_1:
        st.metric(
            "Hunter подключён",
            "Да",
        )

    with usage_col_2:
        st.metric(
            "Осталось кредитов",
            format_credit_number(
                hunter_usage.remaining
            ),
        )

    with usage_col_3:
        st.metric(
            "Использовано",
            format_credit_number(
                hunter_usage.used
            ),
        )

else:
    st.warning(
        f"{hunter_usage.message}. "
        "Бесплатный поиск по сайтам "
        "продолжит работать."
    )


st.markdown(
    "### Настройки усиления"
)

(
    enhancement_col_1,
    enhancement_col_2,
) = st.columns([2, 1])

with enhancement_col_1:
    use_hunter = st.toggle(
        "Использовать усиление Hunter",
        value=False,
        disabled=(
            not hunter_usage.connected
        ),
        help=(
            "Hunter запустится только "
            "для доменов, где бесплатный "
            "поиск не нашёл email."
        ),
    )

with enhancement_col_2:
    maximum_enhancements = (
        st.number_input(
            "Максимум усилений за запуск",
            min_value=1,
            max_value=50,
            value=5,
            step=1,
            disabled=not use_hunter,
            help=(
                "Ограничивает число доменов, "
                "для которых будет вызван Hunter."
            ),
        )
    )


st.markdown(
    """
    <div class="hunter-card">
        <strong>Экономный режим:</strong>
        Hunter не вызывается для сайтов, где Mail Checker уже нашёл email.
        На один домен запрашивается максимум один результат Hunter.
        Фактическое списание проверяется через Hunter Usage API.
    </div>
    """,
    unsafe_allow_html=True,
)


urls_text = st.text_area(
    "Список URL",
    value="",
    placeholder=(
        "https://example.com/article\n"
        "https://another-site.com/\n"
        "https://third-site.com/blog/post"
    ),
    help=(
        "Вставьте по одному URL "
        "в каждой строке."
    ),
)


button_col, caption_col = (
    st.columns([1, 4])
)

with button_col:
    start_search = st.button(
        "Начать поиск",
        type="primary",
        use_container_width=True,
    )

with caption_col:
    st.caption(
        "Для каждого домена выводится "
        "не больше четырёх наиболее "
        "ценных email."
    )


if start_search:
    urls = parse_urls(
        urls_text
    )

    if not urls:
        st.warning(
            "Добавьте хотя бы один URL."
        )

    elif len(urls) > 100:
        st.warning(
            "За один запуск можно проверить "
            "не больше 100 URL."
        )

    else:
        usage_before_run = (
            hunter_client.get_usage()
        )

        with st.spinner(
            "Сначала выполняется бесплатный "
            "поиск по сайтам..."
        ):
            results = search_local_urls(
                urls
            )

        local_found = sum(
            1
            for result in results
            if result_has_email(
                result
            )
        )

        no_email_count = (
            len(results) - local_found
        )

        hunter_calls = 0
        hunter_found = 0

        if (
            use_hunter
            and hunter_usage.connected
            and no_email_count > 0
        ):
            allowed_enhancements = min(
                int(
                    maximum_enhancements
                ),
                no_email_count,
            )

            if (
                usage_before_run.remaining
                is not None
            ):
                allowed_enhancements = min(
                    allowed_enhancements,
                    max(
                        0,
                        int(
                            usage_before_run.remaining
                        ),
                    ),
                )

            if allowed_enhancements > 0:
                with st.spinner(
                    "Усиливаем только сайты "
                    "без найденного email..."
                ):
                    (
                        hunter_calls,
                        hunter_found,
                    ) = apply_hunter_enhancement(
                        results=results,
                        hunter_client=(
                            hunter_client
                        ),
                        maximum_enhancements=(
                            allowed_enhancements
                        ),
                    )

        usage_after_run = (
            hunter_client.get_usage()
        )

        credits_spent = 0

        if (
            usage_before_run.remaining
            is not None
            and usage_after_run.remaining
            is not None
        ):
            credits_spent = max(
                0,
                round(
                    usage_before_run.remaining
                    - usage_after_run.remaining
                ),
            )

        st.session_state[
            "mail_checker_results"
        ] = results

        st.session_state[
            "mail_checker_run_stats"
        ] = {
            "local_found": local_found,
            "hunter_calls": hunter_calls,
            "hunter_found": hunter_found,
            "credits_spent": credits_spent,
            "hunter_remaining": (
                usage_after_run.remaining
            ),
        }


if (
    "mail_checker_results"
    in st.session_state
):
    results = st.session_state[
        "mail_checker_results"
    ]

    stats = st.session_state.get(
        "mail_checker_run_stats",
        {},
    )

    dataframe = results_to_dataframe(
        results
    )

    found_count = sum(
        1
        for result in results
        if result_has_email(
            result
        )
    )

    manual_count = (
        len(results) - found_count
    )

    st.markdown(
        "### Результаты"
    )

    (
        summary_col_1,
        summary_col_2,
        summary_col_3,
        summary_col_4,
    ) = st.columns(4)

    with summary_col_1:
        st.metric(
            "Проверено",
            len(results),
        )

    with summary_col_2:
        st.metric(
            "Email найден",
            found_count,
        )

    with summary_col_3:
        st.metric(
            "Найдено Hunter",
            stats.get(
                "hunter_found",
                0,
            ),
        )

    with summary_col_4:
        st.metric(
            "Нужен ручной поиск",
            manual_count,
        )

    st.markdown(
        f"""
        <div class="result-summary">
            Бесплатно найдено:
            <span class="status-good">
                {stats.get("local_found", 0)}
            </span>
            &nbsp;&nbsp;·&nbsp;&nbsp;
            Hunter-запросов:
            <span class="status-hunter">
                {stats.get("hunter_calls", 0)}
            </span>
            &nbsp;&nbsp;·&nbsp;&nbsp;
            Списано кредитов:
            <strong>
                {stats.get("credits_spent", 0)}
            </strong>
            &nbsp;&nbsp;·&nbsp;&nbsp;
            Осталось:
            <strong>
                {
                    format_credit_number(
                        stats.get(
                            "hunter_remaining"
                        )
                    )
                }
            </strong>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.dataframe(
        dataframe,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Адрес": (
                st.column_config.LinkColumn(
                    "Адрес",
                    width="large",
                )
            ),
            "Приоритетный email": (
                st.column_config.TextColumn(
                    "Приоритетный email",
                    width="medium",
                )
            ),
            "Тип": (
                st.column_config.TextColumn(
                    "Тип",
                    width="medium",
                )
            ),
            "Источник": (
                st.column_config.TextColumn(
                    "Источник",
                    width="small",
                )
            ),
            "Email 2": (
                st.column_config.TextColumn(
                    "Email 2",
                    width="medium",
                )
            ),
            "Email 3": (
                st.column_config.TextColumn(
                    "Email 3",
                    width="medium",
                )
            ),
            "Email 4": (
                st.column_config.TextColumn(
                    "Email 4",
                    width="medium",
                )
            ),
            "Hunter": (
                st.column_config.TextColumn(
                    "Hunter",
                    width="small",
                )
            ),
            "Списано Hunter": (
                st.column_config.NumberColumn(
                    "Списано",
                    width="small",
                    format="%d",
                )
            ),
            "LinkedIn": (
                st.column_config.LinkColumn(
                    "LinkedIn",
                    width="medium",
                )
            ),
            "Advertising page": (
                st.column_config.LinkColumn(
                    "Advertising page",
                    width="medium",
                )
            ),
            "Contact page": (
                st.column_config.LinkColumn(
                    "Contact page",
                    width="medium",
                )
            ),
            "Статус": (
                st.column_config.TextColumn(
                    "Статус",
                    width="small",
                )
            ),
            "Результат": (
                st.column_config.TextColumn(
                    "Результат",
                    width="medium",
                )
            ),
        },
    )

    csv_data = results_to_csv(
        results
    )

    st.download_button(
        label="Скачать результаты CSV",
        data=csv_data,
        file_name=(
            "mail_checker_results.csv"
        ),
        mime="text/csv",
    )

    with st.expander(
        "Показать источники "
        "найденных email"
    ):
        for result in results:
            st.markdown(
                f"**{result.domain or result.url}**"
            )

            if result.best_email not in {
                "",
                "Не найден",
            }:
                st.write(
                    f"1. {result.best_email} — "
                    f"{result.best_email_type}"
                )

                st.caption(
                    "Метод: "
                    f"{result.best_email_method or 'Сайт'}"
                    " · Источник: "
                    f"{result.best_email_source or 'Не указан'}"
                )

            if result.email_2:
                st.write(
                    f"2. {result.email_2} — "
                    f"{result.email_2_type}"
                )

                st.caption(
                    "Метод: "
                    f"{result.email_2_method or 'Сайт'}"
                    " · Источник: "
                    f"{result.email_2_source or 'Не указан'}"
                )

            if result.email_3:
                st.write(
                    f"3. {result.email_3} — "
                    f"{result.email_3_type}"
                )

                st.caption(
                    "Метод: "
                    f"{result.email_3_method or 'Сайт'}"
                    " · Источник: "
                    f"{result.email_3_source or 'Не указан'}"
                )

            if result.email_4:
                st.write(
                    f"4. {result.email_4} — "
                    f"{result.email_4_type}"
                )

                st.caption(
                    "Метод: "
                    f"{result.email_4_method or 'Сайт'}"
                    " · Источник: "
                    f"{result.email_4_source or 'Не указан'}"
                )

            if result.hunter_used == "Да":
                st.caption(
                    f"Hunter: {result.hunter_status}. "
                    "Фактически списано: "
                    f"{result.hunter_credit_change}"
                )

            if result.linkedin:
                st.write(
                    f"LinkedIn: {result.linkedin}"
                )

            if result.advertising_page:
                st.write(
                    "Advertising page: "
                    f"{result.advertising_page}"
                )

            if result.contact_page:
                st.write(
                    "Contact page: "
                    f"{result.contact_page}"
                )

            st.divider()
