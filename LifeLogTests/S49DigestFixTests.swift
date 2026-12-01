import XCTest
@testable import LifeLog

/// s49（2026-12-02）仕事のまとめの写真の読み取りの直し（S49DigestFix.swift）。中身はすべて作りもの。
@MainActor
final class S49DigestFixTests: XCTestCase {
    func testScreenChromeLinesAreDropped() {
        let read = """
        「見本 365」を使用しました、2件失敗 >
        【日付】
        2026年12月1日（火）
        【決まったこと】
        ・見本の画面は12/9対応で合意（15:48 見本 太郎）
        ・メールの返信は見本さんがする
        返信
        Claude は AI であり、間違えることがあります。
        Sonnet 5.5 自動
        接続できません。再試行まで 1 秒後...
        圧縮された会話
        DELL
        Q
        ↓
        ・
        ・なし
        AMS
        """
        let out = S49OCR.dropChrome(read).components(separatedBy: "\n")
        XCTAssertEqual(out, ["【日付】", "2026年12月1日（火）", "【決まったこと】", "・見本の画面は12/9対応で合意（15:48 見本 太郎）",
                             "・メールの返信は見本さんがする", "・なし", "AMS"])
    }

    func testJoinDropsOverlapEvenWithChromeBetween() {
        let first = """
        【日付】2026-12-01
        【決まったこと】
        ・見本の一つ目の決まりごと
        ・見本の二つ目の決まりごと
        返信
        Claude は AI であり、間違えることがあります。
        """
        // 2 枚目の上の端は 1 枚目の終わりと重なる。読み違いで 1 行目だけ違って読めた（続きの重なりは切れる）
        let second = """
        ・見本の一つ目の決まりごど
        ・見本の二つ目の決まりごと
        【自分の宿題】
        ・見本の表を直す
        Sonnet 5.5
        """
        let text = S49OCR.join([first, second])
        XCTAssertEqual(text.components(separatedBy: "見本の二つ目の決まりごと").count - 1, 1, "重なった行は 1 回だけ")
        XCTAssertFalse(text.contains("返信"))
        XCTAssertFalse(text.contains("Sonnet"))
        XCTAssertTrue(text.hasSuffix("・見本の表を直す"))
        let parsed = WorkDigestParser.parse(text)
        XCTAssertEqual(parsed.day, "2026-12-01")
        XCTAssertEqual(parsed.sections.homework, ["見本の表を直す"])
    }

    func testDigestFixIsDecodedFromBoard() throws {
        let json = """
        {"version": 1, "digest_fix": [{"id": "abc-1", "day": "2026-12-01", "text": "【日付】2026-12-01\\n【決まったこと】\\n・見本"},
                                      {"day": "id が無い"}, {"id": "x", "text": 3}]}
        """
        let b = try JSONDecoder().decode(S27WBoard.self, from: Data(json.utf8))
        XCTAssertEqual(b.digestFix.map(\.id), ["abc-1"])
        let old = try JSONDecoder().decode(S27WBoard.self, from: Data(#"{"version": 1}"#.utf8))
        XCTAssertTrue(old.digestFix.isEmpty, "前の形の K2 でも読める")
    }

    func testReplacingOnlyPhotoEntriesById() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let photo = WorkDigest.Entry(id: "ABC-1", day: "2026-12-01", text: "【日付】2026-12-01\n返信\n・見本の決まリ", source: .photo)
        let paste = WorkDigest.Entry(id: "ABC-2", day: "2026-12-01", text: "【日付】2026-12-01\n・貼った文", source: .paste)
        let fixes: [S49DigestFix] = [
            S49DigestFix(id: "abc-1", day: "2026-12-01", text: "【日付】2026-12-01\n【決まったこと】\n・見本の決まり\n"),
            S49DigestFix(id: "abc-2", day: "2026-12-01", text: "【日付】2026-12-01\n【決まったこと】\n・替えない\n"),
            S49DigestFix(id: "zzz", day: "2026-12-01", text: "【日付】2026-12-01\n【決まったこと】\n・無い id\n"),
            S49DigestFix(id: "abc-1", day: "2026-12-01", text: "形の無い文"),
        ]
        let reps = WorkDigest.replacements(fixes, now: now)
        XCTAssertEqual(reps.map(\.id), ["abc-1", "abc-2", "zzz"], "形の読めない文は使わない")
        let result = WorkDigest.replacing([photo, paste], with: reps, now: now)
        XCTAssertEqual(result.changed, 1)
        XCTAssertEqual(result.entries[0].id, "ABC-1", "id は元のまま")
        XCTAssertEqual(result.entries[0].text, "【日付】2026-12-01\n【決まったこと】\n・見本の決まり")
        XCTAssertEqual(result.entries[0].sections?.decided, ["見本の決まり"])
        XCTAssertEqual(result.entries[0].fixedAt, now)
        XCTAssertEqual(result.entries[1], paste, "貼り付けたものは替えない")
        // 2 回目は同じ文なので替えない
        let again = WorkDigest.replacing(result.entries, with: reps, now: now)
        XCTAssertEqual(again.changed, 0)
    }

    func testOldSavedEntriesStillDecode() throws {
        let json = #"[{"id": "A", "day": "2026-12-01", "text": "見本", "source": "photo", "addedAt": 100}]"#
        let got = try JSONDecoder().decode([WorkDigest.Entry].self, from: Data(json.utf8))
        XCTAssertEqual(got.first?.fixedAt, nil)
    }
}
