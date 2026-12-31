import XCTest

/// 2026-12-17（R1217Slim.swift）: 「見る所を絞る」の形を撮る（初めはオン）。見本は作りもの（-screenshotDemo）。
/// 前からある撮影は "-r1217.slim NO" で前の形のまま撮る。ここは 1 回だけ起こして、今日・仕事・人・奥・奥の中を撮る（押して送る物は押さない）
final class R1217SlimTour: XCTestCase {
    private var shot = 0

    override func setUp() {
        continueAfterFailure = true
    }

    private func snap(_ app: XCUIApplication, _ name: String) {
        shot += 1
        let a = XCTAttachment(screenshot: app.screenshot())
        a.name = String(format: "r1217 %03d %@", shot, name)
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

    private func tab(_ app: XCUIApplication, _ name: String) -> Bool {
        let b = app.tabBars.buttons[name]
        guard b.waitForExistence(timeout: 15) else {
            snap(app, "タブが見つからない: " + name)
            return false
        }
        b.tap()
        sleep(2)
        guard app.state == .runningForeground else {
            XCTFail("「\(name)」を開いたら、アプリが落ちた・閉じた")
            return false
        }
        return true
    }

    private func tapID(_ app: XCUIApplication, _ id: String, swipes: Int = 3) -> Bool {
        for i in 0...swipes {
            let e = app.descendants(matching: .any)[id].firstMatch
            if e.exists && e.isHittable {
                e.tap()
                sleep(2)
                return app.state == .runningForeground
            }
            if i < swipes {
                app.swipeUp()
                sleep(1)
            }
        }
        snap(app, "見つからない: " + id)
        return false
    }

    private func back(_ app: XCUIApplication) {
        let b = app.navigationBars.buttons.element(boundBy: 0)
        if b.exists { b.tap(); sleep(1) }
    }

    func testSlimScreens() {
        let app = XCUIApplication()
        app.launchArguments = ["-screenshotDemo", "-AppleLanguages", "(ja)", "-AppleLocale", "ja_JP"]
        app.launch()
        dismissAlerts()

        guard tab(app, "今日") else { return }
        snap(app, "今日")
        XCTAssertFalse(app.navigationBars.buttons["設定"].exists, "今日に歯車が残っている")

        if tab(app, "仕事") {
            snap(app, "仕事")
            if tapID(app, "r1217.work.more", swipes: 4) {
                snap(app, "仕事のもっと見る")
                back(app)
            }
        }
        if tab(app, "人") {
            snap(app, "人")
        }
        // 奥は「今日」の右上（2026-12-31。s87）
        if tab(app, "今日"), tapID(app, "s87.deep", swipes: 0) {
            snap(app, "奥")
            XCTAssertTrue(app.navigationBars.buttons["設定"].exists, "奥に歯車が無い")
            if tapID(app, "r1217.deep.todayMore") {
                snap(app, "今日のほかのカード")
                back(app)
            }
            if tapID(app, "r1217.deep.all") {
                snap(app, "ぜんぶ見る")
                back(app)
            }
        }
    }
}
