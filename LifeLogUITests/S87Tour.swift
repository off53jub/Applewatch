import XCTest

/// 2026-12-31（S87RecordsViews.swift・S87JournalViews.swift）: 記録を手前に出した形を撮る。見本は作りもの（-screenshotDemo）。
/// 今日 → 記録（昨日）→ 日記（日記・時間順・地図）→ 日付を選ぶ。同じ道を、文字を最大にしてもう 1 回
final class S87Tour: XCTestCase {
    private var shot = 0
    private var prefix = ""

    override func setUp() {
        continueAfterFailure = true
    }

    private func snap(_ app: XCUIApplication, _ name: String) {
        shot += 1
        let a = XCTAttachment(screenshot: app.screenshot())
        a.name = String(format: "s87 %03d %@", shot, prefix + name)
        a.lifetime = .keepAlways
        add(a)
    }

    private func dismissAlerts() {
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        for _ in 0..<4 {
            let alert = springboard.alerts.firstMatch
            guard alert.waitForExistence(timeout: 0.7) else { return }
            var tapped = false
            for name in ["許可しない", "Don’t Allow", "Don't Allow", "後で", "Not Now", "OK", "閉じる", "Close"] {
                let b = alert.buttons[name]
                if b.exists { b.tap(); tapped = true; break }
            }
            if !tapped, alert.buttons.count > 0 { alert.buttons.element(boundBy: 0).tap() }
        }
    }

    private func tapID(_ app: XCUIApplication, _ id: String, swipes: Int = 0) -> Bool {
        for i in 0...swipes {
            let e = app.descendants(matching: .any)[id].firstMatch
            if e.waitForExistence(timeout: 5), e.isHittable {
                e.tap()
                sleep(2)
                guard app.state == .runningForeground else {
                    XCTFail("「\(id)」を押したら、アプリが落ちた・閉じた")
                    return false
                }
                return true
            }
            if i < swipes { app.swipeUp(); sleep(1) }
        }
        snap(app, "見つからない: " + id)
        XCTFail("見つからない: " + id)
        return false
    }

    private func back(_ app: XCUIApplication) {
        let b = app.navigationBars.buttons.element(boundBy: 0)
        if b.exists { b.tap(); sleep(1) }
    }

    private func yesterday() -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: Date().addingTimeInterval(-86400))
    }

    private func tour(_ extra: [String]) {
        let app = XCUIApplication()
        app.launchArguments = ["-screenshotDemo", "-AppleLanguages", "(ja)", "-AppleLocale", "ja_JP"] + extra
        app.launch()
        dismissAlerts()

        let records = app.tabBars.buttons["記録"]
        XCTAssertTrue(records.waitForExistence(timeout: 20), "下の入口に「記録」が無い")
        XCTAssertFalse(app.tabBars.buttons["奥"].exists, "下の入口に「奥」が残っている")
        snap(app, "今日")
        guard records.exists else { return }

        records.tap()
        sleep(3)
        snap(app, "記録（開いたとき）")
        if tapID(app, "s87.day." + yesterday()) {
            sleep(3)
            snap(app, "記録（昨日）")
            app.swipeUp()
            sleep(1)
            snap(app, "記録（昨日の下）")
            app.swipeDown()
            app.swipeDown()
            sleep(1)
            if tapID(app, "s87.journal") {
                snap(app, "日記")
                app.swipeUp()
                sleep(1)
                snap(app, "日記の下")
                app.swipeDown()
                app.swipeDown()
                for mode in ["時間順", "地図"] {
                    let b = app.segmentedControls.buttons[mode]
                    if b.waitForExistence(timeout: 3), b.isHittable {
                        b.tap()
                        sleep(3)
                        snap(app, "日記の" + mode)
                    }
                }
                back(app)
            }
        }
        if tapID(app, "s87.calendar") {
            snap(app, "日付を選ぶ")
            let close = app.buttons["閉じる"].firstMatch
            if close.exists { close.tap(); sleep(1) }
        }
        app.tabBars.buttons["今日"].tap()
        sleep(1)
        if tapID(app, "s87.deep") {
            snap(app, "奥")
            if tapID(app, "s87.deep.back") {
                XCTAssertTrue(app.descendants(matching: .any)["s87.deep"].firstMatch.waitForExistence(timeout: 5), "今日へ戻れない")
            }
        }
    }

    func testRecordsFront() {
        tour([])
    }

    func testRecordsFrontLargeText() {
        prefix = "文字最大 "
        tour(["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"])
    }

    func testRecordsFrontDark() {
        prefix = "夜 "
        tour(["-llAppearance", "dark"])
    }
}
