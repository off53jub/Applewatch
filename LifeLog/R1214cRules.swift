import Foundation

// 2026-12-14 外部レビュー 2 回目のうち、iPhone アプリの画面の整理（見やすさと重複）。
// 項目は消さず、まとめる・名前を直す・重複を外すだけ。保存のキーは変えない。テストは LifeLogTests/R1214cTests.swift。
// - 仕事タブ: 「テストの進み」と「テストと不具合の数」が同じ件数なら、件数は片方（テストと不具合の数）だけに出す
// - 使い方: いまの下のタブ（4 つ＋奥 か 前の 5 つ）に合わせて案内し、奥に入った画面は「奥 → 直す」のように道を書く
// - よく変える設定: 設定のいちばん上に固定で出しているスイッチは、よく変える設定の候補から外す

// MARK: - 仕事タブのテストの数

enum R1214cWorkCounts {
    enum Overlap: Equatable, Sendable {
        /// どちらか片方しか無い（前のまま）
        case none
        /// 全体と済が同じ（同じ数を 2 回出さない）
        case same
        /// 両方あって数が違う（並べる理由を出す）
        case differ
    }

    static func overlap(_ t: S34ATestProgress?, _ c: S36ACases?) -> Overlap {
        guard S34ARules.testsLine(t) != nil, S36ARules.casesLine(c) != nil, let t, let c else { return .none }
        if let a = t.total, let b = c.total, let x = t.done, let y = c.done, a == b, x == y { return .same }
        return .differ
    }

    /// 「テストの進み」の 1 行。同じ数のときは件数を出さず、今日の増えた分だけ（無ければ nil）
    static func testsLine(_ t: S34ATestProgress?, cases c: S36ACases?) -> String? {
        guard overlap(t, c) == .same else { return S34ARules.testsLine(t) }
        guard let today = t?.today else { return nil }
        return "今日 +" + String(today) + "（件数は下の「テストと不具合の数」）"
    }

    /// 見出しの右の「残り N」（同じ数のときは下の見出しにあるので出さない）
    static func left(_ t: S34ATestProgress?, cases c: S36ACases?) -> Int? {
        overlap(t, c) == .same ? nil : S34ARules.left(t)
    }

    /// 数が違うときに添える 1 文
    static func note(_ t: S34ATestProgress?, cases c: S36ACases?) -> String? {
        overlap(t, c) == .differ
            ? "下の「テストと不具合の数」とは数えた元と時点が違うため、数が合わないことがあります（足さずに、どちらか片方で見てください）。"
            : nil
    }
}

// MARK: - 使い方の案内

enum R1214cHelp {
    /// 下のタブの説明（いまのタブの並びに合わせる）。fourPlusDeep は S36ATabs.isOn
    static func tabLines(fourPlusDeep: Bool, slim: Bool = false, recordsFront: Bool = false) -> [String] {
        // 2026-12-31: 記録を下の入口に出した形（S87Rules.swift）
        if fourPlusDeep && recordsFront { return S87Text.tabLines(slim: slim) }
        // 2026-12-15: 今日は 3 つの枠に（R1215UIRules.swift）
        let today = "今日: 上から「録音の状態」「次にやること」「本人の対応が要ること」の 3 つの枠です（設定の「今日は上の 3 枚だけ」を切ると前の並び）。録る・印・会議・ライブ字幕は画面の下の1行です。今日の会話といまの状態は「録音の状態」の「今日の記録」を開くと出ます。"
        let tasks = "タスク: 仕事以外のやること・約束。タブの数字は仕事の分も入れた数です。"
        let work = "仕事: 案件の状況・仕事のタスク。職場の Claude の答え（仕事のまとめ）もここから取り込みます。"
        // 見る所を絞るとき（R1217Slim.swift）は、歯車は奥にだけある
        let gear = slim && fourPlusDeep
            ? "設定と点検は、奥の右上の歯車から開きます。画面とスイッチは、今日の右上の「探す」か奥のいちばん上の欄で探せます。"
            : "設定と点検は、どのタブでも右上の歯車から開きます。画面とスイッチは、今日の右上か設定のいちばん上の「探す」で探せます。"
        if fourPlusDeep {
            return [
                today, work, tasks,
                "人: 話した相手ごとのページ。",
                "奥: 直す・記録・ふり返りと、画面の目次（名前で探せます）。",
                "奥 → 直す: AI からの質問・名前を付ける声・聞き間違いなど、答えると記録が正しくなるもの。",
                "奥 → 記録: 言葉や名前で探す・日ごとに読む。上の切り替えで、人・場所・お金と、ふり返り（数のグラフ・物語・いいこと帳・話し方など）も見られます。",
                gear,
            ]
        }
        return [
            today, tasks, work,
            "直す: AI からの質問・名前を付ける声・聞き間違いなど、答えると記録が正しくなるもの。タブの数字がたまっている数です。",
            "記録: 言葉や名前で探す・日ごとに読む。上の切り替えで、人・場所・お金と、ふり返り（数のグラフ・物語・いいこと帳・話し方など）も見られます。",
            gear,
        ]
    }

    /// 「直す」の段の見出し（実際の道）
    static func fixTitle(fourPlusDeep: Bool) -> String {
        fourPlusDeep ? "直す（奥 → 直す）" : "直す"
    }
}
