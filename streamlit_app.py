import csv
import html
import io
import json
import re
import xml.etree.ElementTree as ET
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
MAX_PAGES_PER_SITE = 16
MAX_SITEMAP_URLS = 20
MAX_WORKERS = 6

REQUEST_TIMEOUT = 12
HUNTER_TIMEOUT = 15

HUNTER_DOMAIN_SEARCH_URL = "https://api.hunter.io/v2/domain-search"
HUNTER_USAGE_URL = "https://api.hunter.io/v2/usage"


COMMON_CONTACT_PATHS = (
    "/advertise",
    "/advertising",
    "/advertise-with-us",
    "/advertising-info",
    "/advertising-information",
    "/ad-sales",
    "/media-kit",
    "/mediakit",
    "/press-kit",
    "/rate-card",
    "/partnerships",
    "/partnership",
    "/partner-with-us",
    "/partners",
    "/sponsorship",
    "/sponsor",
    "/collaborate",
    "/collaboration",
    "/contact",
    "/contact-us",
    "/get-in-touch",
    "/about",
    "/about-us",
    "/team",
    "/our-team",
    "/editorial",
    "/editorial-team",
    "/editors",
    "/authors",
    "/contributors",
    "/press",
    "/media",
    "/write-for-us",
    "/contribute",
    "/submit",
    "/guest-post",
)


CONTACT_PAGE_KEYWORDS = {
    "advertise": 180,
    "advertising": 180,
    "advertise-with-us": 180,
    "advertise with us": 180,
    "advertising-info": 176,
    "advertising information": 176,
    "ad-sales": 174,
    "ad sales": 174,
    "media-kit": 170,
    "media kit": 170,
    "mediakit": 170,
    "press-kit": 166,
    "press kit": 166,
    "rate-card": 164,
    "rate card": 164,
    "partnership": 158,
    "partnerships": 158,
    "partner-with-us": 158,
    "partner with us": 158,
    "sponsorship": 154,
    "sponsor": 150,
    "collaboration": 146,
    "collaborate": 146,
    "marketing": 140,
    "business": 136,
    "commercial": 134,
    "sales": 132,
    "editorial": 126,
    "editors": 124,
    "media": 122,
    "press": 120,
    "write-for-us": 116,
    "write for us": 116,
    "contribute": 112,
    "contributors": 112,
    "guest-post": 108,
    "guest post": 108,
    "submit": 104,
    "authors": 100,
    "author": 96,
    "contact": 92,
    "contact-us": 92,
    "contact us": 92,
    "get-in-touch": 90,
    "get in touch": 90,
    "about": 62,
    "about-us": 62,
    "about us": 62,
    "team": 58,
    "our-team": 58,
}


EMAIL_PREFIX_PRIORITY = {
    "advertising": 600,
    "advertise": 598,
    "ads": 596,
    "ad-sales": 594,
    "adsales": 594,
    "adverts": 592,
    "media-sales": 588,
    "mediasales": 588,
    "partnerships": 575,
    "partnership": 573,
    "partners": 570,
    "sponsorship": 568,
    "sponsor": 565,
    "collaborations": 560,
    "collaboration": 558,
    "marketing": 545,
    "business": 538,
    "businessdevelopment": 536,
    "bizdev": 534,
    "commercial": 532,
    "sales": 530,
    "media": 515,
    "editorial": 508,
    "editor": 505,
    "press": 500,
    "pr": 495,
    "content": 485,
    "outreach": 480,
    "publisher": 470,
    "submissions": 460,
    "submit": 455,
    "hello": 320,
    "contact": 315,
    "info": 300,
    "admin": 180,
    "support": 90,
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


FORM_KEYWORDS = (
    "contact",
    "message",
    "subject",
    "your name",
    "your email",
    "email address",
    "send message",
    "submit",
    "get in touch",
    "inquiry",
    "enquiry",
    "request",
    "advertising",
    "partnership",
    "sponsorship",
    "collaboration",
)


FORM_PROVIDER_KEYWORDS = (
    "typeform.com",
    "jotform.com",
    "forms.gle",
    "docs.google.com/forms",
    "hubspot.com",
    "hsforms.com",
    "mailchimp.com",
    "wufoo.com",
    "formstack.com",
    "airtable.com/embed",
    "tally.so",
)


EMAIL_REGEX = re.compile(
    r"(?<![A-Za-z0-9._%+-])"
    r"([A-Za-z0-9._%+-]{1,64}"
    r"@[A-Za-z0-9.-]+\.[A-Za-z]{2,24})"
    r"(?![A-Za-z0-9._%+-])",
    re.IGNORECASE,
)


OBFUSCATED_EMAIL_REGEX = re.compile(
    r"([A-Za-z0-9._%+-]{1,64})"
    r"\s*(?:\[at\]|\(at\)|\sat\s|\{at\})\s*"
    r"([A-Za-z0-9.-]+)"
    r"\s*(?:\[dot\]|\(dot\)|\sdot\s|\{dot\})\s*"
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
        max-width: 1320px;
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

    .info-card,
    .hunter-card,
    .result-summary,
    .site-card {
        background: #ffffff;
        border: 1px solid #dbe3e5;
        border-radius: 14px;
        box-shadow: 0 3px 12px rgba(29, 52, 61, 0.04);
    }

    .info-card {
        padding: 16px 18px;
        margin-bottom: 18px;
    }

    .hunter-card {
        background: #eef3f1;
        border-color: #d0ded9;
        padding: 14px 16px;
        margin: 10px 0 16px;
    }

    .result-summary {
        padding: 14px 16px;
        margin: 14px 0 20px;
    }

    .site-card {
        padding: 18px 20px;
        margin: 0 0 14px;
    }

    .site-title {
        color: #263b40;
        font-size: 1rem;
        font-weight: 700;
        overflow-wrap: anywhere;
        margin-bottom: 10px;
    }

    .site-meta {
        color: #6e7d82;
        font-size: 0.84rem;
        margin-bottom: 12px;
    }

    .email-line {
        border-top: 1px solid #edf1f2;
        padding: 9px 0;
        overflow-wrap: anywhere;
    }

    .email-line:first-of-type {
        border-top: 0;
    }

    .email-number {
        color: #738489;
        display: inline-block;
        min-width: 24px;
        font-weight: 700;
    }

    .email-value {
        color: #253c42;
        font-weight: 700;
    }

    .email-type {
        color: #68797e;
        font-size: 0.84rem;
        margin-left: 25px;
    }

    .status-form {
        color: #755e2d;
        font-weight: 700;
    }

    .status-missing {
        color: #8a6760;
        font-weight: 700;
    }

    .status-found {
        color: #396c58;
        font-weight: 700;
    }

    .small-link {
        font-size: 0.84rem;
        overflow-wrap: anywhere;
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
    http_status: str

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

    contact_form: str
    contact_form_url: str
    linkedin: str
    contact_page: str
    advertising_page: str

    pages_checked: int
    sitemap_checked: str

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
                "User-Agent": "MailChecker/3.0",
            }
        )

    def get_usage(self) -> HunterUsage:
        if not self.api_key:
            return HunterUsage(False, None, None, None, "API-ключ не подключён")

        try:
            response = self.session.get(
                HUNTER_USAGE_URL,
                params={"api_key": self.api_key},
                timeout=HUNTER_TIMEOUT,
            )

            if response.status_code == 401:
                return HunterUsage(False, None, None, None, "Hunter отклонил API-ключ")

            if response.status_code != 200:
                return HunterUsage(
                    False,
                    None,
                    None,
                    None,
                    f"Ошибка Hunter Usage: HTTP {response.status_code}",
                )

            payload = response.json()
            requests_data = payload.get("data", {}).get("requests", {})
            credits = requests_data.get("credits", {})

            if credits:
                remaining = self.to_number(credits.get("remaining"))
                used = self.to_number(credits.get("used"))
                limit = self.to_number(credits.get("available"))
                if limit is None:
                    limit = self.to_number(credits.get("limit"))
                return HunterUsage(True, remaining, used, limit, "Hunter API подключён")

            searches = requests_data.get("searches", {})
            remaining = self.to_number(
                searches.get("available", searches.get("remaining"))
            )
            used = self.to_number(searches.get("used"))
            limit = remaining + used if remaining is not None and used is not None else None

            return HunterUsage(True, remaining, used, limit, "Hunter API подключён")

        except requests.Timeout:
            return HunterUsage(False, None, None, None, "Hunter не ответил вовремя")
        except (requests.RequestException, ValueError, TypeError):
            return HunterUsage(False, None, None, None, "Не удалось получить лимиты Hunter")

    def domain_search(
        self,
        domain: str,
        limit: int = MAX_EMAILS,
    ) -> tuple[list[EmailCandidate], str]:
        if not self.api_key:
            return [], "API-ключ отсутствует"

        try:
            response = self.session.get(
                HUNTER_DOMAIN_SEARCH_URL,
                params={
                    "domain": domain,
                    "api_key": self.api_key,
                    "limit": max(1, min(limit, MAX_EMAILS)),
                },
                timeout=HUNTER_TIMEOUT,
            )

            if response.status_code == 401:
                return [], "Неверный Hunter API-ключ"
            if response.status_code == 429:
                return [], "Лимит Hunter исчерпан"
            if response.status_code != 200:
                return [], f"Hunter HTTP {response.status_code}"

            emails = response.json().get("data", {}).get("emails", [])
            candidates: list[EmailCandidate] = []

            for item in emails[:MAX_EMAILS]:
                email_address = clean_email(str(item.get("value", "")))
                if not is_valid_email(email_address):
                    continue

                confidence = self.to_int(item.get("confidence"))
                email_kind = str(item.get("type") or "").strip()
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
                    source_url = f"Hunter Domain Search: {domain}"

                local_part = email_address.split("@", 1)[0]
                prefix_score = get_prefix_score(local_part)
                email_type = (
                    describe_email_type(local_part)
                    if prefix_score
                    else "Hunter API"
                )

                candidates.append(
                    EmailCandidate(
                        email=email_address,
                        source_url=source_url,
                        score=250 + min(confidence, 100) + prefix_score,
                        email_type=(
                            f"{email_type} · confidence {confidence}%"
                            if confidence
                            else email_type
                        ),
                        discovery_method=(
                            "Hunter API"
                            + (f" · {email_kind}" if email_kind else "")
                        ),
                    )
                )

            if not candidates:
                return [], "Hunter ничего не нашёл"

            return candidates, f"Hunter нашёл: {len(candidates)}"

        except requests.Timeout:
            return [], "Hunter не ответил вовремя"
        except (requests.RequestException, ValueError, TypeError):
            return [], "Ошибка обращения к Hunter"

    @staticmethod
    def to_number(value: Any) -> float | None:
        try:
            return None if value is None else float(value)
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
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;q=0.9,"
                    "image/avif,image/webp,*/*;q=0.8"
                ),
                "Accept-Language": "en-US,en;q=0.9",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
            }
        )

    def search_local(self, input_url: str) -> SearchResult:
        normalized_url = normalize_url(input_url)

        if not normalized_url:
            return empty_result(input_url, "Некорректный URL")

        homepage = get_homepage(normalized_url)
        site_domain = clean_domain(urlparse(homepage).netloc)

        pages_to_check: list[str] = []
        fetched_pages: dict[str, dict] = {}
        discovered_pages: dict[str, int] = {}
        all_candidates: dict[str, EmailCandidate] = {}
        linkedin_urls: set[str] = set()
        form_pages: set[str] = set()

        initial_data = self.fetch_page(normalized_url)
        fetched_pages[normalized_url] = initial_data
        pages_to_check.append(normalized_url)

        main_status = str(initial_data.get("status") or "Нет ответа")

        if initial_data["ok"]:
            self.inspect_page(
                page_data=initial_data,
                homepage=homepage,
                page_candidates=discovered_pages,
                linkedin_urls=linkedin_urls,
                form_pages=form_pages,
            )

        if homepage not in pages_to_check:
            homepage_data = self.fetch_page(homepage)
            fetched_pages[homepage] = homepage_data
            pages_to_check.append(homepage)

            if homepage_data["ok"]:
                self.inspect_page(
                    page_data=homepage_data,
                    homepage=homepage,
                    page_candidates=discovered_pages,
                    linkedin_urls=linkedin_urls,
                    form_pages=form_pages,
                )

        sitemap_urls = self.get_sitemap_contact_urls(homepage)
        sitemap_checked = "Да" if sitemap_urls is not None else "Нет"

        if sitemap_urls:
            for url, score in sitemap_urls.items():
                previous = discovered_pages.get(url, 0)
                if score > previous:
                    discovered_pages[url] = score

        self.add_common_contact_paths(homepage, discovered_pages)

        for contact_url, _score in sorted(
            discovered_pages.items(),
            key=lambda item: item[1],
            reverse=True,
        ):
            if contact_url not in pages_to_check:
                pages_to_check.append(contact_url)

            if len(pages_to_check) >= MAX_PAGES_PER_SITE:
                break

        pages_checked = 0
        working_pages: list[str] = []

        for page_url in pages_to_check:
            page_data = fetched_pages.get(page_url) or self.fetch_page(page_url)

            if not page_data["ok"]:
                continue

            pages_checked += 1
            final_url = page_data["final_url"]
            working_pages.append(final_url)

            self.inspect_page(
                page_data=page_data,
                homepage=homepage,
                page_candidates=discovered_pages,
                linkedin_urls=linkedin_urls,
                form_pages=form_pages,
            )

            page_candidates = self.extract_emails(
                page_html=page_data["html"],
                soup=page_data["soup"],
                source_url=final_url,
                homepage=homepage,
            )
            merge_candidates(all_candidates, page_candidates)

        ranked = rank_candidates(all_candidates, site_domain)

        contact_page = choose_best_page(
            working_pages,
            ("contact", "get-in-touch", "about"),
        )
        advertising_page = choose_best_page(
            working_pages,
            (
                "advertis",
                "media-kit",
                "mediakit",
                "press-kit",
                "partnership",
                "sponsor",
                "collaborat",
                "rate-card",
            ),
        )
        linkedin = choose_linkedin(linkedin_urls)
        contact_form_url = choose_best_form_page(form_pages)

        return build_search_result(
            input_url=input_url,
            domain=site_domain,
            http_status=main_status,
            ranked=ranked,
            linkedin=linkedin,
            contact_page=contact_page,
            advertising_page=advertising_page,
            contact_form_url=contact_form_url,
            pages_checked=pages_checked,
            sitemap_checked=sitemap_checked,
        )

    def inspect_page(
        self,
        page_data: dict,
        homepage: str,
        page_candidates: dict[str, int],
        linkedin_urls: set[str],
        form_pages: set[str],
    ) -> None:
        soup = page_data["soup"]
        current_url = page_data["final_url"]

        self.inspect_page_links(
            soup=soup,
            current_url=current_url,
            homepage=homepage,
            page_candidates=page_candidates,
            linkedin_urls=linkedin_urls,
        )

        if detect_contact_form(soup, current_url):
            form_pages.add(current_url)

    def fetch_page(self, url: str) -> dict:
        try:
            response = self.session.get(
                url,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=True,
            )
            content_type = response.headers.get("Content-Type", "").lower()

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
                and "application/xhtml" not in content_type
            ):
                return {
                    "ok": False,
                    "status": response.status_code,
                    "html": "",
                    "soup": None,
                    "final_url": response.url,
                }

            response.encoding = response.apparent_encoding or response.encoding or "utf-8"
            page_html = response.text

            return {
                "ok": True,
                "status": response.status_code,
                "html": page_html,
                "soup": BeautifulSoup(page_html, "html.parser"),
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

        homepage_domain = clean_domain(urlparse(homepage).netloc)

        for link in soup.find_all("a", href=True):
            href = html.unescape(link.get("href", "")).strip()
            if not href:
                continue

            absolute_url = urljoin(current_url, href)
            parsed = urlparse(absolute_url)
            link_domain = clean_domain(parsed.netloc)

            if is_linkedin_url(absolute_url):
                linkedin_urls.add(clean_external_url(absolute_url))
                continue

            if href.startswith(("mailto:", "tel:", "javascript:", "#")):
                continue

            if parsed.scheme not in {"http", "https"}:
                continue

            link_text = " ".join(link.get_text(" ", strip=True).lower().split())
            searchable = (
                f"{link_text} "
                f"{parsed.path.lower().replace('_', '-')} "
                f"{parsed.query.lower()}"
            )
            score = contact_page_score(searchable)

            if score <= 0:
                continue

            same_domain = link_domain == homepage_domain

            # Внешние страницы допускаются только при очень сильном контактном интенте.
            if not same_domain and score < 130:
                continue

            cleaned_url = clean_page_url(absolute_url)
            previous_score = page_candidates.get(cleaned_url, 0)

            if not same_domain:
                score -= 25

            if score > previous_score:
                page_candidates[cleaned_url] = score

    def get_sitemap_contact_urls(self, homepage: str) -> dict[str, int] | None:
        sitemap_candidates = (
            urljoin(homepage, "/sitemap.xml"),
            urljoin(homepage, "/sitemap_index.xml"),
            urljoin(homepage, "/wp-sitemap.xml"),
        )

        found_urls: dict[str, int] = {}
        checked_any = False

        for sitemap_url in sitemap_candidates:
            response = self.fetch_xml(sitemap_url)
            if response is None:
                continue

            checked_any = True
            self.parse_sitemap_xml(
                xml_text=response,
                base_homepage=homepage,
                found_urls=found_urls,
                depth=0,
            )

            if len(found_urls) >= MAX_SITEMAP_URLS:
                break

        if not checked_any:
            return None

        return dict(
            sorted(
                found_urls.items(),
                key=lambda item: item[1],
                reverse=True,
            )[:MAX_SITEMAP_URLS]
        )

    def fetch_xml(self, url: str) -> str | None:
        try:
            response = self.session.get(
                url,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=True,
            )
            if response.status_code >= 400:
                return None
            text = response.text.strip()
            if not text.startswith("<"):
                return None
            return text
        except requests.RequestException:
            return None

    def parse_sitemap_xml(
        self,
        xml_text: str,
        base_homepage: str,
        found_urls: dict[str, int],
        depth: int,
    ) -> None:
        if depth > 1 or len(found_urls) >= MAX_SITEMAP_URLS:
            return

        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return

        locations = []
        for element in root.iter():
            if element.tag.lower().endswith("loc") and element.text:
                locations.append(element.text.strip())

        for location in locations[:150]:
            if location.lower().endswith(".xml"):
                child_xml = self.fetch_xml(location)
                if child_xml:
                    self.parse_sitemap_xml(
                        child_xml,
                        base_homepage,
                        found_urls,
                        depth + 1,
                    )
                continue

            score = contact_page_score(location.lower())
            if score <= 0:
                continue

            parsed = urlparse(location)
            if clean_domain(parsed.netloc) != clean_domain(urlparse(base_homepage).netloc):
                continue

            cleaned = clean_page_url(location)
            previous = found_urls.get(cleaned, 0)
            if score > previous:
                found_urls[cleaned] = score + 20

            if len(found_urls) >= MAX_SITEMAP_URLS:
                return

    @staticmethod
    def add_common_contact_paths(
        homepage: str,
        candidates: dict[str, int],
    ) -> None:
        for index, path in enumerate(COMMON_CONTACT_PATHS):
            url = urljoin(homepage, path)
            score = 100 - min(index, 50)
            previous = candidates.get(url, 0)
            if score > previous:
                candidates[url] = score

    def extract_emails(
        self,
        page_html: str,
        soup: BeautifulSoup,
        source_url: str,
        homepage: str,
    ) -> list[EmailCandidate]:
        found: dict[str, EmailCandidate] = {}

        for anchor in soup.select('a[href^="mailto:"]'):
            href = html.unescape(anchor.get("href", "")).strip()
            mailto_value = href[7:].split("?")[0]

            for email_address in EMAIL_REGEX.findall(mailto_value):
                save_candidate(
                    found,
                    build_local_candidate(
                        email_address=email_address,
                        source_url=source_url,
                        homepage=homepage,
                        source_score=130,
                        source_name="Прямая mailto-ссылка",
                        discovery_method="Сайт",
                    ),
                )

        visible_text = soup.get_text(" ", strip=True)

        for email_address in EMAIL_REGEX.findall(visible_text):
            save_candidate(
                found,
                build_local_candidate(
                    email_address=email_address,
                    source_url=source_url,
                    homepage=homepage,
                    source_score=95,
                    source_name="Текст страницы",
                    discovery_method="Сайт",
                ),
            )

        for email_address in EMAIL_REGEX.findall(page_html):
            save_candidate(
                found,
                build_local_candidate(
                    email_address=email_address,
                    source_url=source_url,
                    homepage=homepage,
                    source_score=58,
                    source_name="HTML-код страницы",
                    discovery_method="HTML",
                ),
            )

        for local, domain, zone in OBFUSCATED_EMAIL_REGEX.findall(visible_text):
            save_candidate(
                found,
                build_local_candidate(
                    email_address=f"{local}@{domain}.{zone}",
                    source_url=source_url,
                    homepage=homepage,
                    source_score=110,
                    source_name="Скрытый email",
                    discovery_method="Сайт",
                ),
            )

        for element in soup.select("[data-cfemail]"):
            decoded = decode_cloudflare_email(element.get("data-cfemail", ""))
            if decoded:
                save_candidate(
                    found,
                    build_local_candidate(
                        email_address=decoded,
                        source_url=source_url,
                        homepage=homepage,
                        source_score=125,
                        source_name="Cloudflare email",
                        discovery_method="Сайт",
                    ),
                )

        for script in soup.select('script[type="application/ld+json"]'):
            raw = script.string or script.get_text(" ", strip=True)
            for email_address in EMAIL_REGEX.findall(raw):
                save_candidate(
                    found,
                    build_local_candidate(
                        email_address=email_address,
                        source_url=source_url,
                        homepage=homepage,
                        source_score=88,
                        source_name="JSON-LD",
                        discovery_method="JSON-LD",
                    ),
                )

        return list(found.values())


def get_hunter_api_key() -> str:
    try:
        return str(st.secrets.get("HUNTER_API_KEY", "")).strip()
    except Exception:
        return ""


def normalize_url(url: str) -> str:
    value = url.strip()
    if not value:
        return ""

    if not value.startswith(("http://", "https://")):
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
    return urlunparse((parsed.scheme, parsed.netloc, "/", "", "", ""))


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


def clean_external_url(url: str) -> str:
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
    value = domain.lower().split(":")[0]
    return value[4:] if value.startswith("www.") else value


def clean_email(email_address: str) -> str:
    value = html.unescape(email_address)
    value = value.replace("mailto:", "").strip().lower()
    return value.strip(" \t\r\n.,;:!?()[]{}<>\"'")


def contact_page_score(value: str) -> int:
    value = value.lower()
    return max(
        (score for keyword, score in CONTACT_PAGE_KEYWORDS.items() if keyword in value),
        default=0,
    )


def get_prefix_score(local_part: str) -> int:
    normalized = re.sub(r"[^a-z0-9-]", "", local_part.lower())
    return max(
        (
            score
            for prefix, score in EMAIL_PREFIX_PRIORITY.items()
            if normalized == prefix
            or normalized.startswith(prefix)
            or prefix in normalized
        ),
        default=0,
    )


def describe_email_type(local_part: str) -> str:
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
        return "Ads / Advertising — приоритет №1"

    if any(
        word in value
        for word in (
            "partnership",
            "partner",
            "sponsor",
            "collaboration",
        )
    ):
        return "Partnerships / Sponsorship"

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
            "publisher",
        )
    ):
        return "Media / Editorial"

    if value in {"hello", "contact", "info"}:
        return "Общий контакт"

    return "Публичный email"


def email_matches_domain(email_address: str, site_domain: str) -> bool:
    try:
        email_domain = email_address.rsplit("@", 1)[1].lower()
        return (
            email_domain == site_domain
            or email_domain.endswith(f".{site_domain}")
            or site_domain.endswith(f".{email_domain}")
        )
    except (IndexError, ValueError):
        return False


def is_blocked_email(local_part: str, email_domain: str) -> bool:
    if email_domain in BLOCKED_DOMAINS:
        return True
    if local_part in BLOCKED_PREFIXES:
        return True
    return any(local_part.startswith(prefix) for prefix in BLOCKED_PREFIXES)


def is_valid_email(email_address: str) -> bool:
    if not EMAIL_REGEX.fullmatch(email_address):
        return False

    if len(email_address) > 254:
        return False

    local_part, domain = email_address.rsplit("@", 1)

    if len(local_part) > 64 or ".." in email_address:
        return False

    if domain.startswith("-") or domain.endswith("-"):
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
    return not email_address.endswith(invalid_endings)


def build_local_candidate(
    email_address: str,
    source_url: str,
    homepage: str,
    source_score: int,
    source_name: str,
    discovery_method: str,
) -> EmailCandidate | None:
    email_address = clean_email(email_address)

    if not is_valid_email(email_address):
        return None

    local_part, email_domain = email_address.rsplit("@", 1)
    local_lower = local_part.lower()
    email_domain = clean_domain(email_domain)

    if is_blocked_email(local_lower, email_domain):
        return None

    score = source_score
    email_type = source_name
    prefix_score = get_prefix_score(local_lower)

    if prefix_score:
        score += prefix_score
        email_type = describe_email_type(local_lower)

    site_domain = clean_domain(urlparse(homepage).netloc)

    if email_matches_domain(email_address, site_domain):
        score += 100
    else:
        score -= 45

    score += int(contact_page_score(source_url.lower()) * 0.55)

    if local_lower in {"info", "contact", "hello"}:
        score += 10

    return EmailCandidate(
        email=email_address,
        source_url=source_url,
        score=score,
        email_type=email_type,
        discovery_method=discovery_method,
    )


def save_candidate(
    found: dict[str, EmailCandidate],
    candidate: EmailCandidate | None,
) -> None:
    if candidate is None:
        return

    current = found.get(candidate.email)
    if current is None or candidate.score > current.score:
        found[candidate.email] = candidate


def merge_candidates(
    destination: dict[str, EmailCandidate],
    candidates: list[EmailCandidate],
) -> None:
    for candidate in candidates:
        current = destination.get(candidate.email)
        if current is None or candidate.score > current.score:
            destination[candidate.email] = candidate


def rank_candidates(
    candidates: dict[str, EmailCandidate],
    site_domain: str,
) -> list[EmailCandidate]:
    return sorted(
        candidates.values(),
        key=lambda candidate: (
            candidate.score,
            email_matches_domain(candidate.email, site_domain),
        ),
        reverse=True,
    )[:MAX_EMAILS]


def detect_contact_form(soup: BeautifulSoup, page_url: str) -> bool:
    if soup is None:
        return False

    page_text = " ".join(soup.get_text(" ", strip=True).lower().split())
    url_text = page_url.lower()
    page_has_contact_intent = (
        contact_page_score(f"{url_text} {page_text[:3000]}") > 0
    )

    for iframe in soup.find_all("iframe", src=True):
        src = iframe.get("src", "").lower()
        if any(provider in src for provider in FORM_PROVIDER_KEYWORDS):
            return True

    for form in soup.find_all("form"):
        controls = form.find_all(["input", "textarea", "select", "button"])
        if not controls:
            continue

        form_text = " ".join(form.get_text(" ", strip=True).lower().split())
        attributes = " ".join(
            str(form.get(attr, "")).lower()
            for attr in ("action", "id", "class", "name", "aria-label")
        )
        combined = f"{form_text} {attributes}"

        field_types = {
            str(control.get("type", "")).lower()
            for control in controls
            if control.name == "input"
        }
        has_message_field = bool(form.find("textarea"))
        has_email_field = any(
            control.get("type", "").lower() == "email"
            or "email" in str(control.get("name", "")).lower()
            or "email" in str(control.get("placeholder", "")).lower()
            for control in controls
        )
        has_submit = (
            "submit" in field_types
            or bool(form.find("button"))
            or any(
                "submit" in str(control.get("value", "")).lower()
                or "send" in str(control.get("value", "")).lower()
                for control in controls
            )
        )
        keyword_match = any(keyword in combined for keyword in FORM_KEYWORDS)

        if (
            (has_email_field and has_submit)
            or (has_message_field and has_submit)
            or (page_has_contact_intent and keyword_match and has_submit)
        ):
            return True

    return False


def choose_best_page(pages: list[str], keywords: tuple[str, ...]) -> str:
    scored = []
    for page in pages:
        lowered = page.lower()
        matched = sum(1 for keyword in keywords if keyword in lowered)
        if matched:
            scored.append((matched, contact_page_score(lowered), page))

    return max(scored, default=(0, 0, ""))[2]


def choose_best_form_page(form_pages: set[str]) -> str:
    if not form_pages:
        return ""

    return max(
        form_pages,
        key=lambda url: (
            contact_page_score(url.lower()),
            "contact" in url.lower(),
            "advertis" in url.lower(),
        ),
    )


def choose_linkedin(linkedin_urls: set[str]) -> str:
    if not linkedin_urls:
        return ""

    company_links = sorted(
        url for url in linkedin_urls if "/company/" in url.lower()
    )
    return company_links[0] if company_links else sorted(linkedin_urls)[0]


def is_linkedin_url(url: str) -> bool:
    domain = urlparse(url).netloc.lower()
    return domain == "linkedin.com" or domain.endswith(".linkedin.com")


def decode_cloudflare_email(encoded: str) -> str:
    try:
        if not encoded or len(encoded) < 4:
            return ""

        key = int(encoded[:2], 16)
        return "".join(
            chr(int(encoded[index:index + 2], 16) ^ key)
            for index in range(2, len(encoded), 2)
        )
    except (ValueError, TypeError):
        return ""


def build_search_result(
    input_url: str,
    domain: str,
    http_status: str,
    ranked: list[EmailCandidate],
    linkedin: str,
    contact_page: str,
    advertising_page: str,
    contact_form_url: str,
    pages_checked: int,
    sitemap_checked: str,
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

    field_groups = (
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
    )

    for candidate, fields in zip(ranked, field_groups):
        email_field, type_field, source_field, method_field = fields
        values[email_field] = candidate.email
        values[type_field] = candidate.email_type
        values[source_field] = candidate.source_url
        values[method_field] = candidate.discovery_method

    if ranked:
        result_text = f"Найдено: {len(ranked)}"
    elif contact_form_url:
        result_text = "Форма заполнения"
    else:
        result_text = "Не найден"

    return SearchResult(
        url=input_url,
        domain=domain,
        http_status=http_status,
        contact_form="Да" if contact_form_url else "Нет",
        contact_form_url=contact_form_url,
        linkedin=linkedin,
        contact_page=contact_page,
        advertising_page=advertising_page,
        pages_checked=pages_checked,
        sitemap_checked=sitemap_checked,
        hunter_used="Нет",
        hunter_status="Не запускался",
        hunter_credit_change=0,
        result=result_text,
        **values,
    )


def empty_result(url: str, status: str) -> SearchResult:
    return SearchResult(
        url=url,
        domain="",
        http_status=status,
        best_email="",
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
        contact_form="Нет",
        contact_form_url="",
        linkedin="",
        contact_page="",
        advertising_page="",
        pages_checked=0,
        sitemap_checked="Нет",
        hunter_used="Нет",
        hunter_status="Не запускался",
        hunter_credit_change=0,
        result="Не найден",
    )


def parse_urls(raw_text: str) -> list[str]:
    urls = []
    seen = set()

    for line in raw_text.splitlines():
        value = line.strip()
        if value and value not in seen:
            seen.add(value)
            urls.append(value)

    return urls


def search_local_urls(urls: list[str]) -> list[SearchResult]:
    results: list[SearchResult] = []
    progress_bar = st.progress(0)
    progress_text = st.empty()
    total = len(urls)

    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, total)) as executor:
        future_map = {
            executor.submit(MailFinder().search_local, url): url
            for url in urls
        }

        for completed, future in enumerate(as_completed(future_map), start=1):
            original_url = future_map[future]

            try:
                result = future.result()
            except Exception:
                result = empty_result(original_url, "Ошибка обработки")

            results.append(result)
            progress_bar.progress(completed / total)
            progress_text.markdown(
                f"Бесплатный поиск: проверено **{completed} из {total}**"
            )

    order = {url: index for index, url in enumerate(urls)}
    results.sort(key=lambda item: order.get(item.url, 999999))
    progress_text.empty()

    return results


def result_has_email(result: SearchResult) -> bool:
    return bool(result.best_email)


def result_emails(result: SearchResult) -> list[tuple[str, str, str, str]]:
    rows = [
        (
            result.best_email,
            result.best_email_type,
            result.best_email_source,
            result.best_email_method,
        ),
        (
            result.email_2,
            result.email_2_type,
            result.email_2_source,
            result.email_2_method,
        ),
        (
            result.email_3,
            result.email_3_type,
            result.email_3_source,
            result.email_3_method,
        ),
        (
            result.email_4,
            result.email_4_type,
            result.email_4_source,
            result.email_4_method,
        ),
    ]
    return [row for row in rows if row[0]]


def set_result_emails(
    result: SearchResult,
    candidates: list[EmailCandidate],
) -> None:
    current = {
        email: EmailCandidate(email, source, 0, email_type, method)
        for email, email_type, source, method in result_emails(result)
    }

    for candidate in candidates:
        existing = current.get(candidate.email)
        if existing is None or candidate.score > existing.score:
            current[candidate.email] = candidate

    ranked = sorted(current.values(), key=lambda item: item.score, reverse=True)[:MAX_EMAILS]

    empty_fields = {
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

    for key, value in empty_fields.items():
        setattr(result, key, value)

    field_groups = (
        ("best_email", "best_email_type", "best_email_source", "best_email_method"),
        ("email_2", "email_2_type", "email_2_source", "email_2_method"),
        ("email_3", "email_3_type", "email_3_source", "email_3_method"),
        ("email_4", "email_4_type", "email_4_source", "email_4_method"),
    )

    for candidate, fields in zip(ranked, field_groups):
        setattr(result, fields[0], candidate.email)
        setattr(result, fields[1], candidate.email_type)
        setattr(result, fields[2], candidate.source_url)
        setattr(result, fields[3], candidate.discovery_method)


def apply_hunter_enhancement(
    results: list[SearchResult],
    hunter_client: HunterClient,
    maximum_enhancements: int,
) -> tuple[int, int]:
    selected = [
        result
        for result in results
        if not result_has_email(result) and result.domain
    ][:maximum_enhancements]

    if not selected:
        return 0, 0

    progress_bar = st.progress(0)
    progress_text = st.empty()
    calls_made = 0
    emails_found = 0
    total = len(selected)

    for index, result in enumerate(selected, start=1):
        usage_before = hunter_client.get_usage()
        hunter_candidates, hunter_message = hunter_client.domain_search(
            result.domain,
            limit=MAX_EMAILS,
        )
        usage_after = hunter_client.get_usage()

        calls_made += 1
        credit_change = 0

        if (
            usage_before.remaining is not None
            and usage_after.remaining is not None
        ):
            credit_change = max(
                0,
                round(usage_before.remaining - usage_after.remaining),
            )

        result.hunter_used = "Да"
        result.hunter_status = hunter_message
        result.hunter_credit_change = credit_change

        if hunter_candidates:
            emails_found += 1
            set_result_emails(result, hunter_candidates)
            result.result = f"Найдено Hunter: {len(result_emails(result))}"

        progress_bar.progress(index / total)
        progress_text.markdown(
            f"Усиление Hunter: обработано **{index} из {total}**"
        )

    progress_text.empty()
    return calls_made, emails_found


def results_to_csv(results: list[SearchResult]) -> bytes:
    output = io.StringIO()
    fieldnames = list(asdict(results[0]).keys())

    writer = csv.DictWriter(
        output,
        fieldnames=fieldnames,
        delimiter=";",
    )
    writer.writeheader()

    for result in results:
        writer.writerow(asdict(result))

    return output.getvalue().encode("utf-8-sig")


def format_credit_number(value: float | None) -> str:
    if value is None:
        return "Неизвестно"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.1f}"


def escape_text(value: str) -> str:
    return html.escape(value or "")


def render_result_card(result: SearchResult) -> None:
    emails = result_emails(result)

    if emails:
        status_html = (
            f'<span class="status-found">{escape_text(result.result)}</span>'
        )
    elif result.contact_form == "Да":
        status_html = '<span class="status-form">Форма заполнения</span>'
    else:
        status_html = '<span class="status-missing">Не найден</span>'

    email_html = ""

    for index, (email, email_type, source, method) in enumerate(emails, start=1):
        source_part = ""
        if source:
            safe_source = escape_text(source)
            if source.startswith(("http://", "https://")):
                source_part = (
                    f'<div class="email-type">'
                    f'{escape_text(method)} · '
                    f'<a href="{safe_source}" target="_blank">источник</a>'
                    f"</div>"
                )
            else:
                source_part = (
                    f'<div class="email-type">'
                    f'{escape_text(method)} · {safe_source}'
                    f"</div>"
                )

        email_html += (
            '<div class="email-line">'
            f'<span class="email-number">{index}.</span>'
            f'<span class="email-value">{escape_text(email)}</span>'
            f'<div class="email-type">{escape_text(email_type)}</div>'
            f"{source_part}"
            "</div>"
        )

    if not email_html:
        email_html = (
            '<div class="email-line">'
            f"{status_html}"
            "</div>"
        )

    extra_links = []

    if result.contact_form_url:
        extra_links.append(
            f'<a class="small-link" href="{escape_text(result.contact_form_url)}" '
            f'target="_blank">Открыть форму</a>'
        )
    if result.advertising_page:
        extra_links.append(
            f'<a class="small-link" href="{escape_text(result.advertising_page)}" '
            f'target="_blank">Advertising / Partnership</a>'
        )
    if result.contact_page:
        extra_links.append(
            f'<a class="small-link" href="{escape_text(result.contact_page)}" '
            f'target="_blank">Contact page</a>'
        )
    if result.linkedin:
        extra_links.append(
            f'<a class="small-link" href="{escape_text(result.linkedin)}" '
            f'target="_blank">LinkedIn</a>'
        )

    links_html = " &nbsp;·&nbsp; ".join(extra_links)

    st.markdown(
        f"""
        <div class="site-card">
            <div class="site-title">
                <a href="{escape_text(result.url)}" target="_blank">
                    {escape_text(result.url)}
                </a>
            </div>
            <div class="site-meta">
                Домен: {escape_text(result.domain or "—")} ·
                HTTP: {escape_text(result.http_status)} ·
                страниц проверено: {result.pages_checked} ·
                sitemap: {escape_text(result.sitemap_checked)} ·
                Hunter: {escape_text(result.hunter_used)}
            </div>
            {email_html}
            <div style="margin-top:10px;">{links_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

st.title("Mail Checker")
st.markdown(
    '<div class="app-subtitle">'
    "Поиск email для рекламы, аутрича и партнёрских размещений."
    "</div>",
    unsafe_allow_html=True,
)


hunter_api_key = get_hunter_api_key()
hunter_client = HunterClient(hunter_api_key)
hunter_usage = hunter_client.get_usage()


st.markdown(
    """
    <div class="info-card">
        <strong>Как пользоваться</strong><br>
        Вставьте URL — каждый с новой строки. Mail Checker проверит исходную
        страницу, главную, реальные ссылки из меню и футера, контактные URL
        из sitemap.xml, типовые страницы Advertising, Partnerships, Media Kit,
        Editorial, Authors, Contact, About и Team.
        <br><br>
        Если email отсутствует, но найдена форма связи, результат будет:
        <strong>«Форма заполнения»</strong>. Если нет ни email, ни формы:
        <strong>«Не найден»</strong>.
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
    usage_col_1, usage_col_2, usage_col_3 = st.columns(3)

    with usage_col_1:
        st.metric("Hunter подключён", "Да")
    with usage_col_2:
        st.metric(
            "Осталось кредитов",
            format_credit_number(hunter_usage.remaining),
        )
    with usage_col_3:
        st.metric(
            "Использовано",
            format_credit_number(hunter_usage.used),
        )
else:
    st.warning(
        f"{hunter_usage.message}. Бесплатный поиск по сайтам продолжит работать."
    )


st.markdown("### Настройки усиления")
enhancement_col_1, enhancement_col_2 = st.columns([2, 1])

with enhancement_col_1:
    use_hunter = st.toggle(
        "Использовать усиление Hunter",
        value=False,
        disabled=not hunter_usage.connected,
        help=(
            "Hunter запускается только для доменов, где бесплатный поиск "
            "не нашёл email."
        ),
    )

with enhancement_col_2:
    maximum_enhancements = st.number_input(
        "Максимум усилений за запуск",
        min_value=1,
        max_value=50,
        value=5,
        step=1,
        disabled=not use_hunter,
    )


st.markdown(
    """
    <div class="hunter-card">
        <strong>Экономный режим:</strong>
        Hunter не вызывается для сайтов, где уже найден хотя бы один email.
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
    help="Один URL в каждой строке.",
)


button_col, caption_col = st.columns([1, 4])

with button_col:
    start_search = st.button(
        "Начать поиск",
        type="primary",
        use_container_width=True,
    )

with caption_col:
    st.caption(
        "Для каждого домена выводится до четырёх наиболее ценных email."
    )


if start_search:
    urls = parse_urls(urls_text)

    if not urls:
        st.warning("Добавьте хотя бы один URL.")
    elif len(urls) > 100:
        st.warning("За один запуск можно проверить не больше 100 URL.")
    else:
        usage_before_run = hunter_client.get_usage()

        with st.spinner("Выполняется бесплатный поиск по сайтам..."):
            results = search_local_urls(urls)

        local_found = sum(1 for result in results if result_has_email(result))
        form_found = sum(
            1
            for result in results
            if not result_has_email(result) and result.contact_form == "Да"
        )
        no_email_count = len(results) - local_found

        hunter_calls = 0
        hunter_found = 0

        if use_hunter and hunter_usage.connected and no_email_count > 0:
            allowed_enhancements = min(
                int(maximum_enhancements),
                no_email_count,
            )

            if usage_before_run.remaining is not None:
                allowed_enhancements = min(
                    allowed_enhancements,
                    max(0, int(usage_before_run.remaining)),
                )

            if allowed_enhancements > 0:
                with st.spinner(
                    "Hunter проверяет только сайты без найденного email..."
                ):
                    hunter_calls, hunter_found = apply_hunter_enhancement(
                        results=results,
                        hunter_client=hunter_client,
                        maximum_enhancements=allowed_enhancements,
                    )

        usage_after_run = hunter_client.get_usage()

        credits_spent = 0
        if (
            usage_before_run.remaining is not None
            and usage_after_run.remaining is not None
        ):
            credits_spent = max(
                0,
                round(
                    usage_before_run.remaining
                    - usage_after_run.remaining
                ),
            )

        st.session_state["mail_checker_results"] = results
        st.session_state["mail_checker_run_stats"] = {
            "local_found": local_found,
            "form_found": form_found,
            "hunter_calls": hunter_calls,
            "hunter_found": hunter_found,
            "credits_spent": credits_spent,
            "hunter_remaining": usage_after_run.remaining,
        }


if "mail_checker_results" in st.session_state:
    results = st.session_state["mail_checker_results"]
    stats = st.session_state.get("mail_checker_run_stats", {})

    found_count = sum(1 for result in results if result_has_email(result))
    form_count = sum(
        1
        for result in results
        if not result_has_email(result) and result.contact_form == "Да"
    )
    missing_count = len(results) - found_count - form_count

    st.markdown("### Результаты")

    summary_col_1, summary_col_2, summary_col_3, summary_col_4 = st.columns(4)

    with summary_col_1:
        st.metric("Проверено", len(results))
    with summary_col_2:
        st.metric("Email найден", found_count)
    with summary_col_3:
        st.metric("Форма заполнения", form_count)
    with summary_col_4:
        st.metric("Не найден", missing_count)

    st.markdown(
        f"""
        <div class="result-summary">
            Бесплатно найдено:
            <span class="status-good">{stats.get("local_found", 0)}</span>
            &nbsp;&nbsp;·&nbsp;&nbsp;
            Hunter-запросов:
            <span class="status-hunter">{stats.get("hunter_calls", 0)}</span>
            &nbsp;&nbsp;·&nbsp;&nbsp;
            Найдено Hunter:
            <strong>{stats.get("hunter_found", 0)}</strong>
            &nbsp;&nbsp;·&nbsp;&nbsp;
            Списано кредитов:
            <strong>{stats.get("credits_spent", 0)}</strong>
            &nbsp;&nbsp;·&nbsp;&nbsp;
            Осталось:
            <strong>{format_credit_number(stats.get("hunter_remaining"))}</strong>
        </div>
        """,
        unsafe_allow_html=True,
    )

    filter_value = st.radio(
        "Показать",
        options=("Все", "Email найден", "Форма заполнения", "Не найден"),
        horizontal=True,
    )

    filtered_results = results

    if filter_value == "Email найден":
        filtered_results = [result for result in results if result_has_email(result)]
    elif filter_value == "Форма заполнения":
        filtered_results = [
            result
            for result in results
            if not result_has_email(result) and result.contact_form == "Да"
        ]
    elif filter_value == "Не найден":
        filtered_results = [
            result
            for result in results
            if not result_has_email(result) and result.contact_form != "Да"
        ]

    for result in filtered_results:
        render_result_card(result)

    csv_data = results_to_csv(results)

    st.download_button(
        label="Скачать результаты CSV",
        data=csv_data,
        file_name="mail_checker_results.csv",
        mime="text/csv",
    )
