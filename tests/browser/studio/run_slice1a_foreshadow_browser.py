"""Real browser acceptance for Slice 1a: ForeshadowBoard displays, filters, edits, and verifies '待核' (unknown) items."""

import contextlib
import json
import re
import sys as _sys
from pathlib import Path
from uuid import uuid4

import httpx

_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from support.browser import browser_test  # noqa: E402


@browser_test
def main(runtime):
    origin = runtime.origin
    scope_name = "切片1a待核验收-" + uuid4().hex[:6]
    username, password = runtime.new_credentials("studio-author")
    ch1_id = str(uuid4())
    ch2_retire_id = str(uuid4())
    fs_verify_id = str(uuid4())
    fs_retired_payoff_id = str(uuid4())
    fs_stay_unknown_id = str(uuid4())
    missing_ch_id = str(uuid4())

    with httpx.Client(
        base_url=origin, timeout=30, limits=httpx.Limits(max_keepalive_connections=0)
    ) as admin_client:
        auth = (
            admin_client.post(
                "/api/v1/auth/login",
                headers={"x-ncc-client": "console"},
                json={"username": runtime.username, "password": runtime.password},
            )
            .raise_for_status()
            .json()
        )
        admin_csrf = {"x-csrf-token": auth["csrf"]}
        admin_client.post(
            "/api/v1/users",
            headers=admin_csrf,
            json={"username": username, "password": password},
        ).raise_for_status()

    with httpx.Client(
        base_url=origin, timeout=30, limits=httpx.Limits(max_keepalive_connections=0)
    ) as author_client:
        login = (
            author_client.post(
                "/api/v1/auth/login",
                headers={"x-ncc-client": "console"},
                json={"username": username, "password": password},
            )
            .raise_for_status()
            .json()
        )
        headers = {"x-csrf-token": login["csrf"]}
        sid = (
            author_client.post(
                "/api/v1/scopes", headers=headers, json={"name": scope_name, "kind": "book"}
            )
            .raise_for_status()
            .json()["id"]
        )
        change = (
            author_client.post(
                f"/api/v1/scopes/{sid}/changes",
                headers=headers,
                json={
                    "title": "切片1a浏览器待核种子",
                    "base_version": 0,
                    "operations": [
                        {
                            "op": "create",
                            "entity_id": ch1_id,
                            "kind": "chapter",
                            "name": "第一章 寒江铁印",
                            "text": "寒江夜雪，铁炉余火未散。" * 40,
                            "data": {"position": 1, "status": "done"},
                        },
                        {
                            "op": "create",
                            "entity_id": ch2_retire_id,
                            "kind": "chapter",
                            "name": "第二章 待停用终局章",
                            "text": "待停用终局章正文。" * 40,
                            "data": {"position": 2, "status": "done"},
                        },
                        {
                            "op": "create",
                            "entity_id": fs_verify_id,
                            "kind": "伏笔",
                            "name": "待核锚点遗失暗线",
                            "text": "铁炉下露出半枚焦痕铜印",
                            "data": {
                                "line_type": "暗线",
                                "status": "待核",
                                "plan_state": "unknown",
                                "planted_chapter_id": missing_ch_id,
                                "chapter_anchor_missing": True,
                                "expected_chapter": 12,
                                "secret_note": "CNRY_BROWSER_VERIFIED_SECRET",
                            },
                        },
                        {
                            "op": "create",
                            "entity_id": fs_retired_payoff_id,
                            "kind": "伏笔",
                            "name": "停用终章多阶段兑现暗线",
                            "text": "多阶段兑现终章被停用后需弹窗核定恢复",
                            "data": {
                                "line_type": "暗线",
                                "status": "已兑现",
                                "plan_state": "planted",
                                "planted_chapter": 1,
                                "planted_chapter_id": ch1_id,
                                "payoff_chapters": [ch1_id, ch2_retire_id],
                                "observed_chapters": [ch2_retire_id],
                                "secret_note": "CNRY_BROWSER_RETIRED_PAYOFF_SECRET",
                            },
                        },
                        {
                            "op": "create",
                            "entity_id": fs_stay_unknown_id,
                            "kind": "伏笔",
                            "name": "仍待核旧合成暗线",
                            "text": "旧同步合成未核实条",
                            "data": {
                                "line_type": "暗线",
                                "status": "待核",
                                "plan_state": "unknown",
                                "planted_chapter": 1,
                                "expected_chapter": 10,
                                "secret_note": "CNRY_BROWSER_STAY_UNKNOWN",
                            },
                        },
                    ],
                },
            )
            .raise_for_status()
            .json()
        )
        author_client.post(
            f"/api/v1/scopes/{sid}/changes/{change['id']}/adopt",
            headers={**headers, "idempotency-key": f"s1a-b-{uuid4().hex[:8]}"},
            json={},
        ).raise_for_status()

        # Retire ch2_retire_id so fs_retired_payoff_id lands in 待核 with retired payoff_chapters/observed_chapters
        ch2_ent = author_client.get(f"/api/v1/scopes/{sid}/entities/{ch2_retire_id}").raise_for_status().json()
        scope_ver = author_client.get(f"/api/v1/scopes/{sid}").raise_for_status().json()["version"]
        retire_chg = (
            author_client.post(
                f"/api/v1/scopes/{sid}/changes",
                headers=headers,
                json={
                    "title": "停用第二章触发多阶段兑现待核",
                    "base_version": scope_ver,
                    "operations": [{"op": "retire", "entity_id": ch2_retire_id, "expected": ch2_ent["version"]}],
                },
            )
            .raise_for_status()
            .json()
        )
        author_client.post(
            f"/api/v1/scopes/{sid}/changes/{retire_chg['id']}/adopt",
            headers={**headers, "idempotency-key": f"s1a-b-ret-{uuid4().hex[:8]}"},
            json={},
        ).raise_for_status()

        # Before verification: writer/reader hide both unknown rows
        for role in ("writer", "reader"):
            ov_pre = author_client.get(
                f"/api/v1/scopes/{sid}/studio/overview?role={role}&chapter_id={ch1_id}"
            ).raise_for_status().json()
            assert ov_pre["foreshadows"] == []

        with sync_playwright() as p, contextlib.ExitStack() as cleanup:
            chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
            browser = p.chromium.launch(
                headless=True, executable_path=str(chrome) if chrome.exists() else None
            )
            cleanup.callback(browser.close)
            context = browser.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
            page = context.new_page()
            page.set_default_timeout(15000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))

            page.goto(origin + "/work")
            page.get_by_label("账号", exact=True).fill(username)
            page.get_by_label("密码", exact=True).fill(password)
            page.get_by_role("button", name=re.compile(r"登\s*录")).click()
            page.wait_for_url(re.compile(r"/work"))

            # Navigate to Blueprint -> ForeshadowBoard
            nav = page.get_by_role("navigation", name="创作后台导航")
            nav.get_by_role("button", name="大纲与暗线", exact=True).click()
            page.get_by_text("伏笔与明暗灰线", exact=True).click()

            # 1. Under "全部状态", both 待核 cards are visible with explicit isolation badges
            expect(page.locator("article.blueprint-card", has_text="待核锚点遗失暗线")).to_be_visible()
            expect(page.locator("article.blueprint-card", has_text="仍待核旧合成暗线")).to_be_visible()
            expect(page.locator("article.blueprint-card", has_text="待核锚点遗失暗线").get_by_text("待核（已按未公开隔离）")).to_be_visible()
            expect(page.locator("article.blueprint-card", has_text="待核锚点遗失暗线").get_by_text("章节锚点遗失")).to_be_visible()

            # 2. Filter explicitly by "待核" button
            toolbar = page.locator(".blueprint-tools").first
            toolbar.get_by_role("button", name=re.compile(r"^待\s*核$")).click()
            expect(page.locator("section.blueprint-column")).to_have_count(1)
            card = page.locator("article.blueprint-card", has_text="待核锚点遗失暗线")
            expect(card).to_be_visible()
            # Quick resolve & quick drop buttons are BOTH disabled on unknown items (R3-1a-02)
            expect(card.get_by_role("button", name="标成已兑现")).to_be_disabled()
            expect(card.get_by_role("button", name="标为已作废")).to_be_disabled()

            # 3. Click 编辑 -> verify M-1a-01/M-1a-02 guards -> change status to 已埋设, set 埋设章=1 -> save & close modal
            card.get_by_role("button", name=re.compile(r"^编\s*辑$")).click()
            modal = page.get_by_role("dialog", name="编辑伏笔与线索")
            expect(modal).to_be_visible()
            # M-1a-01: helper note visible & "已兑现" option disabled on unknown card
            expect(modal.get_by_text("待核条目不能直接改为「已兑现」")).to_be_visible()
            # M-1a-02: planted_chapter & expected_chapter inputs enforce min=1
            expect(modal.get_by_label("埋设章", exact=True)).to_have_attribute("aria-valuemin", "1")
            expect(modal.get_by_label("期望回收章", exact=True)).to_have_attribute("aria-valuemin", "1")
            # Open status select inside modal, verify 已兑现 is disabled, and pick 已埋设
            modal.get_by_label("状态", exact=True).click()
            expect(
                page.locator(".ant-select-item-option").filter(has_text="已兑现").first
            ).to_have_attribute("aria-disabled", "true")
            page.locator(".ant-select-item-option").filter(has_text="已埋设").first.click()
            modal.get_by_label("埋设章", exact=True).fill("1")
            modal.get_by_role("button", name=re.compile(r"确\s*定|OK")).click()
            expect(modal).not_to_be_visible()

            # 3b. R3-1a-02: Retired multi-stage payoff_chapters/observed_chapters card recovers cleanly via modal (ZERO 409!)
            card_retired = page.locator("article.blueprint-card", has_text="停用终章多阶段兑现暗线")
            expect(card_retired).to_be_visible()
            card_retired.get_by_role("button", name=re.compile(r"^编\s*辑$")).click()
            modal2 = page.get_by_role("dialog", name="编辑伏笔与线索")
            expect(modal2).to_be_visible()
            modal2.get_by_label("状态", exact=True).click()
            page.locator(".ant-select-item-option").filter(has_text="已埋设").last.click()
            modal2.get_by_label("埋设章", exact=True).fill("1")
            modal2.get_by_role("button", name=re.compile(r"确\s*定|OK")).click()
            expect(modal2).not_to_be_visible()

            # 4. Return to "全部状态" -> both verified cards left 待核 and moved to 推进中 (active); third card remains in 待核
            toolbar.get_by_role("button", name="全部状态", exact=True).click()
            unknown_col = page.locator("section.blueprint-column").filter(
                has=page.locator(":scope > h3", has_text="待核")
            )
            active_col = page.locator("section.blueprint-column").filter(
                has=page.locator(":scope > h3", has_text="推进中")
            )
            expect(unknown_col.locator("article.blueprint-card", has_text="仍待核旧合成暗线")).to_be_visible()
            expect(unknown_col.locator("article.blueprint-card", has_text="待核锚点遗失暗线")).to_have_count(0)
            expect(unknown_col.locator("article.blueprint-card", has_text="停用终章多阶段兑现暗线")).to_have_count(0)
            expect(active_col.locator("article.blueprint-card", has_text="待核锚点遗失暗线")).to_be_visible()
            expect(active_col.locator("article.blueprint-card", has_text="停用终章多阶段兑现暗线")).to_be_visible()

            assert errors == [], f"Unexpected browser page errors: {errors}"

        # 5. Post-verification API check: writer & reader see verified items (no secret_note), STILL hide unverified item
        verified_ent = author_client.get(
            f"/api/v1/scopes/{sid}/entities/{fs_verify_id}"
        ).raise_for_status().json()
        assert verified_ent["data"].get("planted_chapter_id") == ch1_id, verified_ent["data"]
        assert not verified_ent["data"].get("chapter_anchor_missing"), verified_ent["data"]
        for role in ("writer", "reader"):
            ov_post = author_client.get(
                f"/api/v1/scopes/{sid}/studio/overview?role={role}&chapter_id={ch1_id}"
            ).raise_for_status().json()
            ids_post = set(f["id"] for f in ov_post["foreshadows"])
            assert ids_post == {fs_verify_id, fs_retired_payoff_id}, (role, ids_post)
            assert "CNRY_BROWSER_" not in json.dumps(ov_post, ensure_ascii=False)

    print(
        json.dumps(
            {
                "synthetic_only": True,
                "browser": "chromium-headless",
                "checks": [
                    "all-status displays unknown column and cards",
                    "unknown filter isolates unverified cards",
                    "quick resolve disabled on unknown card",
                    "edit modal verifies status=已埋设 and planted_chapter=1",
                    "modal closes and returns to board",
                    "verified card moves to active column while unverified stays in unknown",
                    "writer and reader views expose verified card without secret_note and hide unverified card",
                ],
                "page_errors": 0,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
