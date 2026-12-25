import XCTest
@testable import LifeLog

/// 機械の直しのうち、かえって悪くなる型を止める（2026-12-25。CorrectionGuard.swift）。文はどれも作り物
@MainActor
final class CorrectionGuardTests: XCTestCase {
    // MARK: 登録した書き方

    func testRegisteredFixDoesNotTouchOtherEnglishWords() {
        XCTAssertEqual(CorrectionGuard.replacing("piの資料", wrong: "pi", right: "API"), "APIの資料")
        XCTAssertEqual(CorrectionGuard.replacing("その、piのとpi", wrong: "pi", right: "API"), "その、APIのとAPI")
        XCTAssertEqual(CorrectionGuard.replacing("apiの資料", wrong: "pi", right: "API"), "apiの資料", "もう正しく書けている言葉に a を足さない")
        XCTAssertEqual(CorrectionGuard.replacing("pizzaとspirit", wrong: "pi", right: "API"), "pizzaとspirit", "英単語の途中には当てない")
        XCTAssertEqual(CorrectionGuard.replacing("10piとpi2", wrong: "pi", right: "API"), "10piとpi2")
        XCTAssertEqual(CorrectionGuard.replacing("piとapiとpi", wrong: "pi", right: "API"), "APIとapiとAPI")
    }

    func testRegisteredFixInJapaneseWorksAsBefore() {
        XCTAssertEqual(CorrectionGuard.replacing("大事な機会を使う機会", wrong: "機会", right: "機械"), "大事な機械を使う機械")
        XCTAssertEqual(CorrectionGuard.replacing("X機会Y", wrong: "機会", right: "機械"), "X機械Y")
        XCTAssertEqual(CorrectionGuard.replacing("そのまま", wrong: "", right: "x"), "そのまま")
        XCTAssertEqual(CorrectionGuard.replacing("", wrong: "pi", right: "API"), "")
        // 片方の端だけが英字の言葉は、英字の側だけを見る
        XCTAssertEqual(CorrectionGuard.replacing("大pi", wrong: "大pi", right: "大API"), "大API")
        XCTAssertEqual(CorrectionGuard.replacing("大pizza", wrong: "大pi", right: "大API"), "大pizza")
    }

    // MARK: 夜の聞き直し

    func testNightRewriteThatSwallowsTheNextLineIsRefused() {
        let next = "明日の午前中に資料を直して、午後の会議の前に送ります。"
        XCTAssertTrue(CorrectionGuard.spills(old: "はい。", new: "はい。明日の午前中に資料を直して、午後の会議の前に送ります。", others: [next]))
        // 長くならなくても、となりの行と 10 字続けて同じなら使わない
        XCTAssertTrue(CorrectionGuard.spills(old: "きのうの話はまた今度にしましょうか", new: "明日の午前中に資料を直して", others: [next]))
        // となりの行が分からなくても、とても長くなる書き換えは使わない
        XCTAssertTrue(CorrectionGuard.spills(old: "はい。", new: "はい、それでは来週の月曜日の朝にもう一度集まりましょう。", others: []))
    }

    func testNightRewriteOfTheSameLineIsKept() {
        let next = "明日の午前中に資料を直します。"
        XCTAssertFalse(CorrectionGuard.spills(old: "余った勇気を使う", new: "余った有給を使う", others: [next]))
        XCTAssertFalse(CorrectionGuard.spills(old: "はい", new: "はい、そうですね", others: [next]))
        // 前から同じ言葉があった行は、直してよい
        XCTAssertFalse(CorrectionGuard.spills(old: "明日の午前中に資料を治します", new: "明日の午前中に資料を直します",
                                              others: ["ええと、明日の午前中に資料をお願いします"]))
        XCTAssertFalse(CorrectionGuard.spills(old: "同じ", new: "同じ", others: ["同じ"]))
    }

    // MARK: 言語モデルの直し

    func testAddedWordsAreBaseless() {
        XCTAssertEqual(CorrectionGuard.baseless(original: "公開して。", fixed: "先に公開して。"), "adds")
        XCTAssertEqual(CorrectionGuard.baseless(original: "調整いただければ", fixed: "調整いただければと思います。"), "adds")
        XCTAssertEqual(CorrectionGuard.baseless(original: "あかきました", fixed: "これがあきました"), "kana")
        XCTAssertEqual(CorrectionGuard.baseless(original: "そうなんだいたい", fixed: "そうなんだ大体"), "kana")
    }

    func testSoundAlikeFixesAreKept() {
        XCTAssertNil(CorrectionGuard.baseless(original: "余った勇気を使う", fixed: "余った有給を使う"), "漢字を別の漢字に")
        XCTAssertNil(CorrectionGuard.baseless(original: "古いクレーターが", fixed: "古いクレカが"), "カタカナ")
        XCTAssertNil(CorrectionGuard.baseless(original: "さんじに行く", fixed: "3時に行く"), "数字")
        XCTAssertNil(CorrectionGuard.baseless(original: "えっと明日です", fixed: "明日です"), "消すだけ")
        XCTAssertNil(CorrectionGuard.baseless(original: "今日は、晴れ", fixed: "今日は晴れ。"), "句読点だけ")
        XCTAssertNil(CorrectionGuard.baseless(original: "消えた行", fixed: ""))
        let long = String(repeating: "あ", count: 600)
        XCTAssertNil(CorrectionGuard.baseless(original: long, fixed: long + "い"), "長すぎる行は調べない")
    }

    func testPreFilterKeepsWhatAnotherRecognizerHeard() {
        let original = ["公開して", "公開して", "余った勇気を使う"]
        let fixed = ["先に公開して", "先に公開して", "余った有給を使う"]
        XCTAssertEqual(Pipeline.preFilterFixes(original: original, fixed: fixed), ["公開して", "公開して", "余った有給を使う"])
        XCTAssertEqual(Pipeline.preFilterFixes(original: original, fixed: fixed, alternatives: ["", "ぜんぜん違う文 ／ 先に公開して", ""]),
                       ["公開して", "先に公開して", "余った有給を使う"], "ほかの音声認識もそう聞いていれば残す")
        // 数が合わなくても落ちない
        XCTAssertEqual(Pipeline.preFilterFixes(original: original, fixed: fixed, alternatives: ["先に公開して"]),
                       ["先に公開して", "公開して", "余った有給を使う"])
    }
}
