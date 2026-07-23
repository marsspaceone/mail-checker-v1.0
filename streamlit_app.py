import csv
import html
import io
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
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


MAX_EMAILS = 3
MAX_CONTACT_PAGES = 7
MAX_WORKERS = 6
REQUEST_TIMEOUT = 12


DEFAULT_URLS = """https://parade.com/astrology/12-magical-nights-ritual
https://www.dreamdictionary.org/
https://www.astro.com/horoscope
https://www.astroyogi.com/horoscopes/daily
https://numerologist.com/
https://chicagoanalysis.org/blog/psychoanalysis/dream-interpretation/
https://ethony.com/dream-interpretation-tarot-spread/"""


CONTACT_PAGE_KEYWORDS = {
    "advertise": 120,
    "advertising": 120,
    "advertisement": 115,
    "advertise-with-us": 120,
    "advertise with us": 120,
    "media-kit": 115,
    "media kit": 115,
    "ad-sales": 115,
    "ad sales": 115,
    "partnership": 108,
    "partnerships": 108,
    "partner-with-us": 108,
    "partner with us": 108,
    "sponsorship": 105,
    "sponsor": 102,
    "collaboration": 100,
    "collaborate": 100,
    "marketing": 96,
    "business": 92,
    "editorial": 90,
    "media": 88,
    "press": 86,
    "write-for-us": 84,
    "write for us": 84,
    "contribute": 82,
    "contributors": 82,
    "guest-post": 80,
    "guest post": 80,
    "contact": 70,
    "contact-us": 70,
    "contact us": 70,
    "about": 45,
    "about-us": 45,
    "about us": 45,
    "team": 40,
}


EMAIL_PREFIX_PRIORITY = {
    "advertising": 300,
    "advertise": 298,
    "ads": 296,
    "ad-sales": 294,
    "adsales": 294,
    "adverts": 292,
    "media-sales": 288,
    "mediasales": 288,
    "partnerships": 280,
    "partnership": 278,
    "partners": 276,
    "sponsorship": 274,
    "sponsor": 272,
    "collaborations": 268,
    "collaboration": 266,
    "marketing": 260,
    "business": 254,
    "businessdevelopment": 252,
    "bizdev": 250,
    "commercial": 248,
    "sales": 246,
    "media": 238,
    "editorial": 232,
    "editor": 230,
    "press": 226,
    "pr": 222,
    "content": 214,
    "outreach": 210,
    "hello": 170,
    "contact": 165,
    "info": 150,
    "admin": 100,
    "support": 50,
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
        background: #f5f7f8;
        color: #253238;
    }

    .block-container {
        max-width: 1450px;
        padding-top: 1.8rem;
        padding-bottom: 3rem;
    }

    h1 {
        color: #243238;
        font-size: 2.2rem !important;
        font-weight: 720 !important;
        letter-spacing: -0.03em;
        margin-bottom: 0.2rem !important;
    }

    h2, h3 {
        color: #2f4148;
    }

    .app-subtitle {
        color: #66777d;
        font-size: 1rem;
        margin-bottom: 1.6rem;
    }

    .info-card {
        background: #ffffff;
        border: 1px solid #dce4e6;
        border-radius: 14px;
        padding: 16px 18px;
        margin-bottom: 18px;
        box-shadow: 0 3px 12px rgba(29, 52, 61, 0.04);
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
        border: 1px solid #ccd8da;
        border-radius: 12px;
        color: #253238;
        min-height: 230px;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        font-size: 0.95rem;
        line-height: 1.5;
    }

    div[data-testid="stTextArea"] textarea:focus {
        border-color: #779a94;
        box-shadow: 0 0 0 1px #779a94;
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

    div[data-testid="stDownloadButton"] button:hover {
        border-color: #6f8c88;
        background: #edf3f2;
        color: #263b3f;
    }

    div[data-testid="stDataFrame"] {
        background: #ffffff;
        border: 1px solid #dce4e6;
        border-radius: 12px;
        overflow: hidden;
    }

    div[data-testid="stProgress"] > div > div {
        background-color: #668e87;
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


@dataclass
class SearchResult:
    url: str
    domain: str
    status: str
    best_email: str
    best_email_type: str
    best_email_source: str
    email_2: str
    email_2_type: str
    email_2_source: str
    email_3: str
    email_3_type: str
    email_3_source: str
    pages_checked: int
    result: str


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
                "Upgrade-Insecure-Requests": "1",
            }
        )

    def search(self, input_url: str) -> SearchResult:
        normalized_url = self.normalize_url(input_url)

        if not normalized_url:
            return self.empty_result(input_url, "Некорректный URL")

        homepage = self.get_homepage(normalized_url)
        site_domain = self.clean_domain(urlparse(homepage).netloc)

        pages_to_check: list[str] = []
        fetched_pages: dict[str, dict] = {}
        contact_candidates: dict[str, int] = {}

        initial_data = self.fetch_page(normalized_url)
        fetched_pages[normalized_url] = initial_data
        pages_to_check.append(normalized_url)

        if initial_data["ok"]:
            self.collect_contact_links(
                soup=initial_data["soup"],
                current_url=initial_data["final_url"],
                homepage=homepage,
                candidates=contact_candidates,
            )

        if homepage not in pages_to_check:
            homepage_data = self.fetch_page(homepage)
            fetched_pages[homepage] = homepage_data
            pages_to_check.append(homepage)

            if homepage_data["ok"]:
                self.collect_contact_links(
                    soup=homepage_data["soup"],
                    current_url=homepage_data["final_url"],
                    homepage=homepage,
                    candidates=contact_candidates,
                )

        for contact_url, _score in sorted(
            contact_candidates.items(),
            key=lambda item: item[1],
            reverse=True,
        ):
            if contact_url not in pages_to_check:
                pages_to_check.append(contact_url)

            if len(pages_to_check) >= MAX_CONTACT_PAGES:
                break

        all_candidates: dict[str, EmailCandidate] = {}
        pages_checked = 0
        main_status = str(initial_data.get("status") or "Нет ответа")

        for page_url in pages_to_check:
            page_data = fetched_pages.get(page_url)

            if page_data is None:
                page_data = self.fetch_page(page_url)

            pages_checked += 1

            if not page_data["ok"]:
                continue

            candidates = self.extract_emails(
                page_html=page_data["html"],
                soup=page_data["soup"],
                source_url=page_data["final_url"],
                homepage=homepage,
            )

            for candidate in candidates:
                current = all_candidates.get(candidate.email)

                if current is None or candidate.score > current.score:
                    all_candidates[candidate.email] = candidate

        ranked = sorted(
            all_candidates.values(),
            key=lambda candidate: (
                candidate.score,
                self.email_matches_domain(candidate.email, site_domain),
            ),
            reverse=True,
        )[:MAX_EMAILS]

        values = {
            "best_email": "",
            "best_email_type": "",
            "best_email_source": "",
            "email_2": "",
            "email_2_type": "",
            "email_2_source": "",
            "email_3": "",
            "email_3_type": "",
            "email_3_source": "",
        }

        field_groups = [
            ("best_email", "best_email_type", "best_email_source"),
            ("email_2", "email_2_type", "email_2_source"),
            ("email_3", "email_3_type", "email_3_source"),
        ]

        for candidate, fields in zip(ranked, field_groups):
            email_field, type_field, source_field = fields
            values[email_field] = candidate.email
            values[type_field] = candidate.email_type
            values[source_field] = candidate.source_url

        if ranked:
            result_text = f"Найдено: {len(ranked)}"
        else:
            values["best_email"] = "Не найден"
            result_text = "Нужен ручной поиск"

        return SearchResult(
            url=input_url,
            domain=site_domain,
            status=main_status,
            pages_checked=pages_checked,
            result=result_text,
            **values,
        )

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

            if "text/html" not in content_type and "application/xhtml" not in content_type:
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

    def collect_contact_links(
        self,
        soup: BeautifulSoup,
        current_url: str,
        homepage: str,
        candidates: dict[str, int],
    ) -> None:
        if soup is None:
            return

        homepage_domain = self.clean_domain(urlparse(homepage).netloc)

        for link in soup.find_all("a", href=True):
            href = html.unescape(link.get("href", "")).strip()

            if not href or href.startswith(
                ("mailto:", "tel:", "javascript:", "#")
            ):
                continue

            absolute_url = urljoin(current_url, href)
            parsed = urlparse(absolute_url)

            if parsed.scheme not in {"http", "https"}:
                continue

            link_domain = self.clean_domain(parsed.netloc)

            if link_domain != homepage_domain:
                continue

            link_text = " ".join(
                link.get_text(" ", strip=True).lower().split()
            )

            searchable = (
                f"{link_text} "
                f"{parsed.path.lower().replace('_', '-')} "
                f"{parsed.query.lower()}"
            )

            score = self.contact_page_score(searchable)

            if score <= 0:
                continue

            cleaned_url = self.clean_page_url(absolute_url)
            previous_score = candidates.get(cleaned_url, 0)

            if score > previous_score:
                candidates[cleaned_url] = score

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
                self.add_candidate(
                    found=found,
                    email_address=email_address,
                    source_url=source_url,
                    homepage=homepage,
                    source_score=90,
                    source_name="Прямая mailto-ссылка",
                )

        visible_text = soup.get_text(" ", strip=True)

        for email_address in EMAIL_REGEX.findall(visible_text):
            self.add_candidate(
                found=found,
                email_address=email_address,
                source_url=source_url,
                homepage=homepage,
                source_score=65,
                source_name="Текст страницы",
            )

        for email_address in EMAIL_REGEX.findall(page_html):
            self.add_candidate(
                found=found,
                email_address=email_address,
                source_url=source_url,
                homepage=homepage,
                source_score=40,
                source_name="HTML-код страницы",
            )

        for local, domain, zone in OBFUSCATED_EMAIL_REGEX.findall(visible_text):
            self.add_candidate(
                found=found,
                email_address=f"{local}@{domain}.{zone}",
                source_url=source_url,
                homepage=homepage,
                source_score=70,
                source_name="Скрытый email",
            )

        for element in soup.select("[data-cfemail]"):
            encoded = element.get("data-cfemail", "")
            decoded = self.decode_cloudflare_email(encoded)

            if decoded:
                self.add_candidate(
                    found=found,
                    email_address=decoded,
                    source_url=source_url,
                    homepage=homepage,
                    source_score=85,
                    source_name="Cloudflare email",
                )

        return list(found.values())

    def add_candidate(
        self,
        found: dict[str, EmailCandidate],
        email_address: str,
        source_url: str,
        homepage: str,
        source_score: int,
        source_name: str,
    ) -> None:
        email_address = self.clean_email(email_address)

        if not self.is_valid_email(email_address):
            return

        local_part, email_domain = email_address.rsplit("@", 1)
        local_lower = local_part.lower()
        email_domain = self.clean_domain(email_domain)

        if self.is_blocked_email(local_lower, email_domain):
            return

        score = source_score
        email_type = source_name

        prefix_score = self.get_prefix_score(local_lower)

        if prefix_score:
            score += prefix_score
            email_type = self.describe_email_type(local_lower)

        site_domain = self.clean_domain(urlparse(homepage).netloc)

        if self.email_matches_domain(email_address, site_domain):
            score += 65
        else:
            score -= 25

        page_score = self.contact_page_score(source_url.lower())
        score += int(page_score * 0.45)

        if local_lower in {"info", "contact", "hello"}:
            score += 8

        candidate = EmailCandidate(
            email=email_address,
            source_url=source_url,
            score=score,
            email_type=email_type,
        )

        current = found.get(email_address)

        if current is None or candidate.score > current.score:
            found[email_address] = candidate

    @staticmethod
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

    @staticmethod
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

    @staticmethod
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

    @staticmethod
    def clean_domain(domain: str) -> str:
        value = domain.lower().split(":")[0]

        if value.startswith("www."):
            value = value[4:]

        return value

    @staticmethod
    def clean_email(email_address: str) -> str:
        value = html.unescape(email_address)
        value = value.replace("mailto:", "")
        value = value.strip().lower()
        value = value.strip(" \t\r\n.,;:!?()[]{}<>\"'")

        return value

    @staticmethod
    def contact_page_score(value: str) -> int:
        best_score = 0

        for keyword, score in CONTACT_PAGE_KEYWORDS.items():
            if keyword in value:
                best_score = max(best_score, score)

        return best_score

    @staticmethod
    def get_prefix_score(local_part: str) -> int:
        normalized = re.sub(r"[^a-z0-9-]", "", local_part.lower())
        best_score = 0

        for prefix, score in EMAIL_PREFIX_PRIORITY.items():
            if (
                normalized == prefix
                or normalized.startswith(prefix)
                or prefix in normalized
            ):
                best_score = max(best_score, score)

        return best_score

    @staticmethod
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
            )
        ):
            return "Media / Editorial"

        if value in {"hello", "contact", "info"}:
            return "Общий контакт"

        return "Публичный email"

    @staticmethod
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

    @staticmethod
    def is_blocked_email(local_part: str, email_domain: str) -> bool:
        if email_domain in BLOCKED_DOMAINS:
            return True

        if local_part in BLOCKED_PREFIXES:
            return True

        return any(
            local_part.startswith(prefix)
            for prefix in BLOCKED_PREFIXES
        )

    @staticmethod
    def is_valid_email(email_address: str) -> bool:
        if not EMAIL_REGEX.fullmatch(email_address):
            return False

        if len(email_address) > 254:
            return False

        local_part, domain = email_address.rsplit("@", 1)

        if len(local_part) > 64:
            return False

        if ".." in email_address:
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

    @staticmethod
    def decode_cloudflare_email(encoded: str) -> str:
        try:
            if not encoded or len(encoded) < 4:
                return ""

            key = int(encoded[:2], 16)
            decoded = []

            for index in range(2, len(encoded), 2):
                decoded.append(
                    chr(int(encoded[index:index + 2], 16) ^ key)
                )

            return "".join(decoded)

        except (ValueError, TypeError):
            return ""

    @staticmethod
    def empty_result(url: str, status: str) -> SearchResult:
        return SearchResult(
            url=url,
            domain="",
            status=status,
            best_email="Не найден",
            best_email_type="",
            best_email_source="",
            email_2="",
            email_2_type="",
            email_2_source="",
            email_3="",
            email_3_type="",
            email_3_source="",
            pages_checked=0,
            result="Нужен ручной поиск",
        )


def parse_urls(raw_text: str) -> list[str]:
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


def search_all_urls(urls: list[str]) -> list[SearchResult]:
    results: list[SearchResult] = []
    progress_bar = st.progress(0)
    progress_text = st.empty()

    completed = 0
    total = len(urls)

    with ThreadPoolExecutor(
        max_workers=min(MAX_WORKERS, total)
    ) as executor:
        future_map = {
            executor.submit(MailFinder().search, url): url
            for url in urls
        }

        for future in as_completed(future_map):
            original_url = future_map[future]

            try:
                result = future.result()
            except Exception:
                result = MailFinder.empty_result(
                    original_url,
                    "Ошибка обработки",
                )

            results.append(result)
            completed += 1

            progress_bar.progress(completed / total)
            progress_text.markdown(
                f"Проверено **{completed} из {total}**"
            )

    order = {url: index for index, url in enumerate(urls)}
    results.sort(key=lambda item: order.get(item.url, 999999))

    progress_text.empty()

    return results


def results_to_dataframe(results: list[SearchResult]) -> pd.DataFrame:
    rows = []

    for result in results:
        rows.append(
            {
                "Адрес": result.url,
                "Приоритетный email": result.best_email,
                "Тип контакта": result.best_email_type,
                "Email 2": result.email_2,
                "Email 3": result.email_3,
                "Статус": result.status,
                "Результат": result.result,
                "Проверено страниц": result.pages_checked,
            }
        )

    return pd.DataFrame(rows)


def results_to_full_csv(results: list[SearchResult]) -> bytes:
    output = io.StringIO()
    fieldnames = [
        "url",
        "domain",
        "status",
        "result",
        "pages_checked",
        "best_email",
        "best_email_type",
        "best_email_source",
        "email_2",
        "email_2_type",
        "email_2_source",
        "email_3",
        "email_3_type",
        "email_3_source",
    ]

    writer = csv.DictWriter(
        output,
        fieldnames=fieldnames,
        delimiter=";",
    )

    writer.writeheader()

    for result in results:
        writer.writerow(asdict(result))

    return output.getvalue().encode("utf-8-sig")


st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

st.title("Mail Checker")
st.markdown(
    '<div class="app-subtitle">'
    "Поиск публичных email для аутрича, рекламы и партнёрских размещений."
    "</div>",
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="info-card">
        <strong>Как пользоваться</strong><br>
        Вставьте адреса сайтов или страниц — каждый URL с новой строки.
        Сервис проверит исходную страницу, главную страницу и наиболее
        подходящие разделы сайта: Advertising, Partnerships, Media,
        Editorial, Contact и About.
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

urls_text = st.text_area(
    "Список URL",
    value=DEFAULT_URLS,
    placeholder=(
        "https://example.com/article\n"
        "https://another-site.com/\n"
        "https://third-site.com/blog/post"
    ),
    help="Вставляйте по одному URL в каждой строке.",
)

left_column, right_column = st.columns([1, 4])

with left_column:
    start_search = st.button(
        "Найти email",
        type="primary",
        use_container_width=True,
    )

with right_column:
    st.caption(
        "С одного сайта выводится не больше трёх наиболее ценных email."
    )

if start_search:
    urls = parse_urls(urls_text)

    if not urls:
        st.warning("Добавьте хотя бы один URL.")
    elif len(urls) > 200:
        st.warning(
            "За один запуск можно проверить не больше 200 URL."
        )
    else:
        with st.spinner(
            "Идёт анализ сайтов. Это может занять несколько минут..."
        ):
            st.session_state["mail_checker_results"] = search_all_urls(urls)

if "mail_checker_results" in st.session_state:
    results = st.session_state["mail_checker_results"]
    dataframe = results_to_dataframe(results)

    found_count = sum(
        1
        for result in results
        if result.best_email not in {"", "Не найден"}
    )

    manual_count = len(results) - found_count

    st.markdown("### Результаты")

    st.markdown(
        f"""
        <div class="result-summary">
            Проверено сайтов: <strong>{len(results)}</strong>&nbsp;&nbsp;·&nbsp;&nbsp;
            <span class="status-good">Email найден: {found_count}</span>
            &nbsp;&nbsp;·&nbsp;&nbsp;
            <span class="status-empty">Нужен ручной поиск: {manual_count}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.dataframe(
        dataframe,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Адрес": st.column_config.LinkColumn(
                "Адрес",
                display_text=None,
                width="large",
            ),
            "Приоритетный email": st.column_config.TextColumn(
                "Приоритетный email",
                width="medium",
            ),
            "Тип контакта": st.column_config.TextColumn(
                "Тип контакта",
                width="medium",
            ),
            "Email 2": st.column_config.TextColumn(
                "Email 2",
                width="medium",
            ),
            "Email 3": st.column_config.TextColumn(
                "Email 3",
                width="medium",
            ),
            "Статус": st.column_config.TextColumn(
                "Статус",
                width="small",
            ),
            "Результат": st.column_config.TextColumn(
                "Результат",
                width="medium",
            ),
            "Проверено страниц": st.column_config.NumberColumn(
                "Страниц",
                width="small",
                format="%d",
            ),
        },
    )

    csv_data = results_to_full_csv(results)

    st.download_button(
        label="Скачать результаты CSV",
        data=csv_data,
        file_name="mail_checker_results.csv",
        mime="text/csv",
    )

    with st.expander("Показать источники найденных email"):
        for result in results:
            if result.best_email in {"", "Не найден"}:
                continue

            st.markdown(f"**{result.domain or result.url}**")
            st.write(
                f"1. {result.best_email} — "
                f"{result.best_email_type or 'Публичный email'}"
            )

            if result.best_email_source:
                st.caption(
                    f"Источник: {result.best_email_source}"
                )

            if result.email_2:
                st.write(
                    f"2. {result.email_2} — "
                    f"{result.email_2_type or 'Публичный email'}"
                )

                if result.email_2_source:
                    st.caption(
                        f"Источник: {result.email_2_source}"
                    )

            if result.email_3:
                st.write(
                    f"3. {result.email_3} — "
                    f"{result.email_3_type or 'Публичный email'}"
                )

                if result.email_3_source:
                    st.caption(
                        f"Источник: {result.email_3_source}"
                    )

            st.divider()
