import json
import re
import time
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

BASE_URL = "https://lc100e.github.io/"
OUTPUT_FILE = "lc100_fsm.jsonl"
DATE_PATTERN = re.compile(r"\(\s*(\d{4}\.\d+)\s*-\s*\)")
MARKET_PATTERN = re.compile(r"\[\s*([^\]]+)\s*\]")

def extract_metadata(title: str) -> dict:
    date_match = DATE_PATTERN.search(title)
    market_match = MARKET_PATTERN.search(title)
    return {
        "vehiculo": "LC100",
        "subtema": title.strip() or "Sin titulo",
        "corte_fecha": f"{date_match.group(1)}-" if date_match else "base",
        "mercado_serie": market_match.group(1).strip() if market_match else "General",
    }

def clean_html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    lines = [re.sub(r"\s+", " ", line).strip() for line in soup.get_text("\n").splitlines()]
    return "\n".join([line for line in lines if line])

def main():
    records = []
    visited = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(BASE_URL, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(1500)

        links = page.eval_on_selector_all(
            "a[href]",
            "els => els.map(e => ({ href: e.getAttribute('href'), text: (e.innerText || e.textContent || '').trim() }))"
        )

        targets = []
        for item in links:
            href = (item.get("href") or "").strip()
            if not href or href.startswith("#") or href.startswith("mailto:"):
                continue
            full_url = urljoin(BASE_URL, href).split("#")[0]
            if urlparse(full_url).netloc != urlparse(BASE_URL).netloc:
                continue
            if full_url not in visited:
                visited.add(full_url)
                targets.append((full_url, item.get("text") or "Sin titulo"))

        print(f"Enlaces encontrados: {len(targets)}")

        for idx, (url, title) in enumerate(targets, start=1):
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(600)
                body_text = clean_html_to_text(page.content())
                if len(body_text) < 40:
                    continue
                meta = extract_metadata(title)
                records.append({
                    "id": f"lc100_{len(records)+1:05d}",
                    **meta,
                    "url_origen": url,
                    "texto": f"Título: {meta['subtema']}\nCorte: {meta['corte_fecha']}\nMercado/Serie: {meta['mercado_serie']}\n\n{body_text}",
                })
                print(f"[{idx}/{len(targets)}] Extraído: {meta['subtema']} ({meta['corte_fecha']})")
                time.sleep(0.15)
            except Exception as e:
                print(f"[{idx}/{len(targets)}] Error en {url}: {e}")

        browser.close()

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"\nListo: {len(records)} registros guardados en {OUTPUT_FILE}")

if __name__ == "__main__":
    main()