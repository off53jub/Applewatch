import XCTest
@testable import LifeLog

/// s71（2026-12-11）: ショートカットの「この端末の録音をオンにする」は、まず開かずに始め、
/// iOS に断られたときだけ LifeLog を表に出して始める（Shared/Intents/LifeLogIntents.swift）
final class S71Tests: XCTestCase {
    func testForegroundOnlyWhenTheAppSaysNotRecording() {
        // 開かずに始められたら、表には出さない
        XCTAssertFalse(S71ShortcutStart.needsForeground(recording: true))
        // 断られた（録音していない）ときだけ、表に出して始め直す
        XCTAssertTrue(S71ShortcutStart.needsForeground(recording: false))
        // アプリの準備がまだで答えが無いときは、何もしない（届いた操作は起動後にアプリが実行する）
        XCTAssertFalse(S71ShortcutStart.needsForeground(recording: nil))
    }

    func testForegroundTriesAreFew() {
        // 表に出してからの試しは 2 回まで（ショートカットを長く待たせない）
        XCTAssertEqual(S71ShortcutStart.foregroundTries, 2)
    }
}
