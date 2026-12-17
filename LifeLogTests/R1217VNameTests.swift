import XCTest
@testable import LifeLog

/// 2026-12-17（R1217VName.swift）: 「この声は誰？」のカードの「名前を書く」欄。作り物の番号・名前だけ
final class R1217VNameTests: XCTestCase {
    private func person(_ id: String, name: String? = nil) -> SpeakerLabeler.Person {
        SpeakerLabeler.Person(id: id, name: name, context: nil)
    }

    private func ask(kind: String = "voice", answer: String = "pick", choices: [String]? = ["てすと", "自分"],
                     group: String? = "voice_top") -> ReviewItem {
        ReviewItem(id: "q1", kind: kind, question: "人物11 は、だれですか", answer: answer, choices: choices,
                   group: group, speaker_id: "11")
    }

    // MARK: 欄を出すか

    func testOfferedOnlyForNameAsksAnsweredByButtons() {
        XCTAssertTrue(R1217VName.offered(ask()))
        XCTAssertTrue(R1217VName.offered(ask(kind: "other", group: "voice_top")))
        XCTAssertFalse(R1217VName.offered(ask(answer: "yesno", choices: nil)))
        XCTAssertFalse(R1217VName.offered(ask(kind: "other", group: "other")))
    }

    // MARK: 送れる名前

    func testValueTrimsAndRejectsNonNames() {
        XCTAssertEqual(R1217VName.value("  はなこ　\n"), "はなこ")
        XCTAssertNil(R1217VName.value(""))
        XCTAssertNil(R1217VName.value("   "))
        XCTAssertNil(R1217VName.value("分からない"))
        XCTAssertNil(R1217VName.value("あとで"))
        XCTAssertNil(R1217VName.value("人物12"))
        XCTAssertNil(R1217VName.value(String(repeating: "あ", count: 21)))
        XCTAssertEqual(R1217VName.value(String(repeating: "あ", count: 20)), String(repeating: "あ", count: 20))
    }

    // MARK: 送るとどうなるか

    func testPreviewRenamesWhenNoOneHasTheName() {
        let note = R1217VName.preview("はなこ", number: "11", people: [person("11")])
        XCTAssertEqual(note, "この声に「はなこ」という名前を付けます（これまでの行も直ります）")
    }

    func testPreviewMergesIntoSomeoneWithTheSameName() {
        let note = R1217VName.preview("はなこ", number: "11", people: [person("11"), person("20", name: "はなこ")])
        XCTAssertEqual(note, "「はなこ」と同じ人としてまとめます")
    }

    func testPreviewQuietForUnknown() {
        XCTAssertEqual(R1217VName.preview("知らない人", number: "11", people: [person("11")]), "知らない人として、もう聞きません")
    }

    func testPreviewOnlySendsWhenVoiceIsNotAnUnnamedPersonHere() {
        let sendOnly = "答えとして送ります（この端末の声は変えません）"
        XCTAssertEqual(R1217VName.preview("はなこ", number: "11", people: []), sendOnly)
        XCTAssertEqual(R1217VName.preview("はなこ", number: "11", people: [person("11", name: "てすと")]), sendOnly)
        XCTAssertNil(R1217VName.preview("分からない", number: "11", people: [person("11")]))
    }
}
