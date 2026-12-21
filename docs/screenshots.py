"""Rebuild the two README images with 'python -m docs.screenshots' and Chrome."""
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from naukri.demo import generate


def main():
    output = Path(__file__).resolve().parent
    with TemporaryDirectory() as temp, sync_playwright() as pw:
        dashboard = generate(Path(temp))
        filters = max(dashboard.parent.glob("*-filters.html"))
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(offline=True, service_workers="block", java_script_enabled=False,
                                    viewport={"width": 1120, "height": 1200}, device_scale_factor=1.5)
            for source, target in [(dashboard, "report.png"), (filters, "filters.png")]:
                page.set_content(source.read_text(encoding="utf-8"))
                table = page.locator("section").first.bounding_box()
                page.screenshot(path=output / target, clip=dict(
                    x=0, y=0, width=1120, height=round(table["y"] + table["height"]) + 8))
        finally:
            browser.close()


if __name__ == "__main__":
    main()
