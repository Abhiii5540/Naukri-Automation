"""Capture the README images from a fresh fictional demo using Chrome offline."""
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from naukri.demo import generate


def main():
    output = Path(__file__).resolve().parent
    with TemporaryDirectory() as temp, sync_playwright() as pw:
        dashboard = generate(Path(temp))
        filters = max(dashboard.parent.glob("*-filters.html"))
        scores = max(dashboard.parent.glob("*-matches.html"))
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            width = 1120
            page = browser.new_page(offline=True, service_workers="block", java_script_enabled=False,
                                    viewport={"width": width, "height": 2400}, device_scale_factor=1.5)

            def capture(source, target, last, *, first=None):
                page.set_content(source.read_text(encoding="utf-8"))
                page.get_by_text("Offline demo", exact=False).first.wait_for(state="visible")
                top = round(page.locator(first).bounding_box()["y"]) - 10 if first else 0
                box = page.locator(last).bounding_box()
                bottom = round(box["y"] + box["height"]) + 8
                page.screenshot(path=output / target, clip=dict(
                    x=0, y=top, width=width, height=bottom - top))

            capture(dashboard, "report.png", "section:first-of-type")
            capture(dashboard, "confirmed.png", "#confirmed", first="#confirmed")
            capture(scores, "scores.png", ".results tbody tr:nth-child(4)", first=".results")
            capture(filters, "filters.png", "section:first-of-type")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
