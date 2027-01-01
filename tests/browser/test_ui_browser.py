"""Explicit browser suite against Django's temporary PostgreSQL and in-memory mailbox."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_urlsafe

import pytest
from django.core import mail
from pytest_django.live_server_helper import LiveServer

pytest.importorskip("playwright", reason="Install the browser group to run the UI suite")
from playwright.sync_api import Browser, FilePayload, Page, Route, expect, sync_playwright

AXE = Path(__file__).parent / "vendor/axe-core-4.10.3/axe.min.js"
SIZES = [(360, 800), (768, 1024), (1440, 900)]


def check_list(page: Page, lang: str) -> None:
    trigger = page.locator("#id_timezone-trigger")
    trigger.press("Enter")
    search = page.locator(".combo-popup:visible input")
    expect(search).to_be_focused()
    search.fill("xyzunknown")
    expect(page.locator(".combo-popup:visible [role=status]")).to_have_text(
        "Совпадений нет" if lang == "ru" else "No results"
    )
    search.fill("Moscow")
    audit(page)
    search.press("Escape")
    expect(trigger).to_be_focused()
    trigger.press("Enter")
    page.keyboard.press("Tab")
    expect(page.locator("#id_base_currency-trigger")).to_be_focused()


def check_csv(page: Page, scripts: bool) -> None:
    data = b"Date;Description;Amount\n2024-10-10;Studio;-10.99\n"
    data += b"2024-11-10;Studio;-10.99\n2024-12-10;Studio;-12.99\n"
    statement: FilePayload = {"name": "example.csv", "mimeType": "text/csv", "buffer": data}
    page.goto("/imports/")
    if scripts:
        submit(page)
        expect(page.locator("#csv-upload .errorlist").first).to_be_focused()
        audit(page)
    page.set_input_files("#id_statement", statement)
    if scripts:
        # Hold the real request until the live region shows the loading state.
        pending: list[Route] = []
        page.route("**/imports/headers/", pending.append, times=1)
        submit(page)
        expect(page.locator("#csv-form button[type=submit]")).to_be_disabled()
        expect(page.locator("#csv-form [data-csv-status]")).not_to_be_empty()
        expect(page.locator("#id_encoding-trigger")).to_be_enabled()
        pending.pop().continue_()
    else:
        submit(page)
    page.locator("#id_date_column").wait_for(state="attached")
    if scripts:
        expect(page.locator("#csv-upload h2")).to_be_focused()
        audit(page)
    else:
        page.set_input_files("#id_statement", statement)
    for name, value in dict(
        date_column="0",
        date_format="iso",
        description="1",
        amount="2",
        decimal=".",
        fixed="USD",
        direction="negative",
    ).items():
        if scripts:
            page.locator(f"#id_{name}-trigger").click()
            label = page.locator(f"#id_{name} option[value='{value}']").inner_text()
            page.get_by_role("option", name=label, exact=True).click()
        else:
            page.select_option(f"#id_{name}", value)
        expect(page.locator(f"#id_{name}")).to_have_value(value)
    submit(page)
    confirm = page.locator("button[formaction*='/confirm/']")
    expect(confirm).to_be_visible()
    if scripts:
        audit(page)
    confirm.click()
    batch = page.url
    page.locator("main a[href$='/candidates/']").click()
    if scripts:
        audit(page)
    page.locator("ul.workspace-list a").first.click()
    expect(page.locator(".csv-data")).to_have_count(3)
    if scripts:
        audit(page)
        page.locator('a[href$="/new/"]').click()
        audit(page)
    page.goto(batch)
    if scripts:
        audit(page)
    page.locator("a[href$='/delete/']").click()
    if scripts:
        audit(page)
    page.locator("button[name=delete]").click()
    expect(page.locator("#history")).to_be_visible()
    expect(page.locator("#history + ul a")).to_have_count(0)


@pytest.fixture
def browser(live_server: LiveServer) -> Iterator[Browser]:
    with sync_playwright() as driver:
        with driver.chromium.launch() as chromium:
            yield chromium


def audit(page: Page) -> None:
    expect(page.locator("main h1")).to_have_count(1)
    broken = page.evaluate("""() => [...document.querySelectorAll('a[href^="#"], label[for]')]
        .filter(el => !document.getElementById(el.htmlFor || el.hash.slice(1)))
        .map(el => el.outerHTML.slice(0, 100))""")
    assert not broken, (page.url, broken)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), page.url
    assert page.evaluate("""() => [...document.querySelectorAll('.combo-popup:not([hidden])')]
        .every(el => el.getBoundingClientRect().left >= 0 &&
                     el.getBoundingClientRect().right <= innerWidth)"""), page.url
    if not page.evaluate("Boolean(window.axe)"):
        page.evaluate(AXE.read_text("utf8"))
    issues = page.evaluate("""async () => {
        const result = await axe.run(document, {runOnly: {type: 'tag',
            values: ['wcag2a','wcag2aa','wcag21a','wcag21aa','best-practice']}});
        return result.violations.map(v => [v.id, v.nodes.map(n => n.target).slice(0, 3)]);
    }""")
    assert not issues, (page.url, issues)


def check_sizes(page: Page) -> None:
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        audit(page)


def submit(page: Page) -> None:
    page.locator("main form button.button").first.click()


def register(page: Page) -> str:
    email = "demo@example.test"
    password = token_urlsafe(24)
    page.goto("/accounts/signup/")
    page.fill("#id_email", email)
    page.fill("#id_password1", password)
    page.fill("#id_password2", password)
    submit(page)
    page.wait_for_url("**/verification-sent/")
    page.goto(next(line for line in mail.outbox[-1].body.splitlines() if line.startswith("http")))
    page.fill("#id_password", password)
    submit(page)
    page.wait_for_url("**/login/")
    page.fill("#id_username", email)
    page.fill("#id_password", password)
    submit(page)
    page.wait_for_url("**/dashboard/")
    return password


def subscribe(page: Page, scripts: bool, name: str = "Cloud Studio") -> None:
    page.goto("/subscriptions/new/")
    page.locator("a[href*='categories/new/']").click()
    page.fill("#id_name", "Studio")
    submit(page)
    page.wait_for_url("**/subscriptions/new/")
    page.fill("#id_name", name)
    page.fill("#id_amount", "1234.50")
    if scripts:
        trigger = page.locator("#id_category-trigger")
        trigger.press("Enter")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        expect(trigger).to_be_focused()
        page.locator("#id_anchor_date").press("Alt+ArrowDown")
        page.keyboard.press("Enter")
    else:
        page.select_option("#id_category", label="Studio")
        page.fill("#id_anchor_date", datetime.now(UTC).date().isoformat())
    submit(page)
    expect(page.locator("h1")).to_have_text(name)


@pytest.mark.parametrize(
    ("lang", "width", "scripts"),
    [("ru", 360, True), ("en", 1440, True), ("ru", 360, False), ("en", 1440, False)],
)
def test_journey(
    live_server: LiveServer, browser: Browser, lang: str, width: int, scripts: bool
) -> None:
    with browser.new_page(
        base_url=live_server.url,
        locale=lang,
        viewport={"width": width, "height": 900},
        java_script_enabled=scripts,
    ) as page:
        page.set_default_timeout(4000)
        password = register(page)
        expect(page.locator("html")).to_have_attribute("lang", lang)
        subscribe(page, scripts)
        page.goto("/calendar/")
        page.locator('a[href*="/pay/"]').first.click()
        submit(page)
        expect(page.locator(".messages")).to_be_visible()
        page.goto("/payments/")
        page.locator("main a[href*='by=payment']").click()
        paid = page.locator(".payment-row")
        expect(paid).to_contain_text("Cloud Studio")
        expect(paid).to_contain_text("1 234,50 RUB" if lang == "ru" else "1,234.50 RUB")
        if scripts:
            page.goto("/analytics/")
            expect(page.locator(".report-grid table").first).to_be_visible()
            audit(page)
        check_csv(page, scripts)
        page.goto("/settings/")
        other = "en" if lang == "ru" else "ru"
        if scripts:
            page.locator("#id_locale-trigger").press("Enter")
            page.keyboard.press("End" if other == "en" else "Home")
            page.keyboard.press("Enter")
        else:
            page.select_option("#id_locale", other)
        submit(page)
        expect(page.locator("html")).to_have_attribute("lang", other)
        page.fill("#export input[type=password]", password)
        with page.expect_download() as downloaded:
            page.locator("#export button.button").click()
        assert downloaded.value.suggested_filename.endswith(".json")
        page.goto("/accounts/delete/")
        page.fill("#id_password", password)
        submit(page)
        expect(page.locator(".errorlist")).to_be_visible()
        if scripts:
            audit(page)
        page.fill("#id_password", password)
        page.check("#id_confirm")
        submit(page)
        expect(page).to_have_url(live_server.url + "/")


@pytest.mark.parametrize("lang", ["ru", "en"])
def test_screens(live_server: LiveServer, browser: Browser, lang: str) -> None:
    with browser.new_page(base_url=live_server.url, locale=lang) as page:
        for path in [
            "/",
            "/accounts/login/",
            "/accounts/signup/",
            "/accounts/resend/",
            "/accounts/password-reset/",
            "/missing/",
            "/accounts/verification-sent/",
            "/accounts/reset/complete/",
            "/accounts/reset/bad/expired/",
        ]:
            page.goto(path)
            check_sizes(page)
        register(page)
        check_sizes(page)
        page.goto("/subscriptions/")
        expect(page.locator(".empty-state")).to_be_visible()
        check_sizes(page)
        subscribe(page, True, "X" * 160)
        detail = page.url
        page.goto("/settings/categories/")
        category_edit = page.locator("a[href$='/edit/']").first.get_attribute("href")
        category_archive = page.locator("a[href$='/archive/']").first.get_attribute("href")
        assert category_edit and category_archive
        page.goto("/calendar/")
        pay = page.locator('a[href*="/pay/"]').first.get_attribute("href")
        skip = page.locator('a[href*="/skip/"]').first.get_attribute("href")
        assert pay and skip
        for path in [
            category_edit,
            category_archive,
            pay,
            skip,
            detail,
            detail + "edit/",
            detail + "archive/",
            detail + "pause/",
            detail + "cancel/",
            "/settings/",
            "/dashboard/",
            "/calendar/",
            "/payments/",
            "/analytics/",
            "/subscriptions/",
            "/subscriptions/new/",
            "/settings/categories/",
            "/settings/categories/new/",
            "/settings/rates/",
            "/imports/",
            "/imports/candidates/",
            "/notifications/",
            "/notifications/preferences/",
            "/accounts/delete/",
        ]:
            response = page.goto(path)
            assert response and response.ok, path
            assert page.url == (path if path.startswith("http") else live_server.url + path)
            expect(page.locator("html")).to_have_attribute("lang", lang)
            check_sizes(page)
            if path == "/settings/":
                for width, height in SIZES:
                    page.set_viewport_size({"width": width, "height": height})
                    check_list(page, lang)
        page.goto(detail + "pause/")
        submit(page)
        page.locator("a[href$='/resume/']").click()
        audit(page)
        page.goto("/notifications/preferences/")
        page.check("#id_enabled")
        for box in page.locator("input[name=offsets]").all():
            box.uncheck()
        submit(page)
        expect(page.locator("fieldset .errorlist")).to_be_visible()
        audit(page)
        page.goto("/subscriptions/new/")
        submit(page)
        expect(page.locator("#id_name")).to_be_focused()
        audit(page)
        page.locator("#id_anchor_date").press("Alt+ArrowDown")
        expect(page.locator("dialog")).to_be_visible()
        expect(page.locator("dialog [tabindex='0']")).to_be_focused()
        page.keyboard.press("ArrowRight")
        audit(page)
        page.keyboard.press("Escape")
        expect(page.locator(".date-toggle").first).to_be_focused()
        check_csv(page, True)
        page.locator(".sidebar form[action$='/logout/'] button").click()
        page.goto("/accounts/password-reset/")
        page.fill("#id_email", "demo@example.test")
        submit(page)
        audit(page)
        page.goto(
            next(line for line in mail.outbox[-1].body.splitlines() if line.startswith("http"))
        )
        audit(page)
        replacement = token_urlsafe(24)
        page.fill("#id_new_password1", replacement)
        page.fill("#id_new_password2", replacement)
        submit(page)
        page.wait_for_url("**/reset/complete/")
        audit(page)


@pytest.mark.parametrize("lang", ["ru", "en"])
def test_examples_and_error_pages(live_server: LiveServer, browser: Browser, lang: str) -> None:
    with browser.new_page(base_url=live_server.url, locale=lang) as page:
        page.goto("/")
        expect(page.locator(".metric-value").first).to_contain_text(
            "4 490" if lang == "ru" else "4,490"
        )
        page.keyboard.press("Control+k")
        search = page.locator(".quick-search input")
        expect(search).to_be_focused()
        search.fill("xyzunknown")
        expect(page.locator(".no-matches")).to_be_visible()
        search.clear()
        page.locator(".expand-list").click()
        expect(page.locator("#payment-list li:visible")).to_have_count(6)
        page.locator("#category-filter-trigger").click()
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        expect(page.locator("#payment-list li:visible")).to_have_count(1)
        page.goto("/accounts/signup/")
        page.locator("main input[name=csrfmiddlewaretoken]").evaluate("el=>el.remove()")
        submit(page)
        expect(page.locator("h1")).to_contain_text("403")
        audit(page)
        page.locator("main a").click()
        expect(page).to_have_url(live_server.url + "/")
