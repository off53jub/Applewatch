import Foundation

// 2026-12-17: 見る所を絞る（本人「画面や機能が多すぎてどこ見ればいいか分からない」）。
// 11/17〜12/17 の開いた数: 1,048 回のうち半分以上が 今日・設定・タスク・人・確かめる。数える画面 100 のうち、開いたのは 55。
// 消した画面は無い。奥へ下げるだけ。奥の「見る所を絞る」を切ると前の形に戻る（初めはオン）。
// - 今日: 「ほかのカード」の行を今日から外し、中身は奥の「今日のほかのカード」へ
// - 仕事: 上は 帯・状況（今日の一手）・自分のタスク。ほかは「もっと見る」の先へ
// - 人: 人のページを根にし、声の名前付け・整理は「声の整理」の先へ
// - 奥: よく開くもの・前の入口・今日のほかのカード・「ぜんぶ見る」だけ。目次の全部は「ぜんぶ見る」の先へ
// - 設定: 歯車は奥にだけ（点検の「いま本人がすること」は残す。家の PC の版の行は、今日のカードを畳んだ人にはここにしか出ない）
// - 知らせから今日に来るカード（夜の10秒・朝のまとめ・休日・約束・自分を知る）は、絞っても今日に残す
// テストは LifeLogTests/R1217SlimTests.swift。

enum R1217Slim {
    static let key = "r1217.slim"

    /// いまオンか（初めはオン）
    static var on: Bool {
        let d = UserDefaults.standard
        return active(d.object(forKey: key) as? Bool ?? true, tabs: d.object(forKey: S36ATabs.onKey) as? Bool ?? true)
    }

    /// 画面の自動撮影（-screenshotDemo）では、起動の引数で形を決める。前からある撮影は -r1217SlimOff で前の形
    static let demoOffArgument = "-r1217SlimOff"
    static func demoValue(arguments: [String]) -> Bool { !arguments.contains(demoOffArgument) }

    /// 絞るのは、下の入口が 4 つ＋奥のときだけ（前の 5 つのときは奥が無く、外したものへ行けなくなる）
    static func active(_ slim: Bool, tabs: Bool) -> Bool { slim && tabs }

    /// 右上の歯車を出すか（絞るときは奥にだけ）
    static func showsGear(slim: Bool, deep: Bool) -> Bool { !slim || deep }

    /// 知らせを押すと「今日」が開くカード（夜の10秒・朝のまとめ・休日・約束・自分を知る）。
    /// 奥へ下げると、知らせから来ても見当たらないので、絞るときも今日の「次にやること」に残す（中身があるときだけ出るカード）
    static let noticeCards: Set<S24Today.Card> = [.nightMood, .morningBrief, .holiday, .promises, .knowMe]

    /// 今日の枠。絞るときは「ほかのカード」の行を外し、知らせから来るカードは「次にやること」へ上げる。
    /// 残りの more は奥の「今日のほかのカード」で見せる
    static func todayPlan(_ plan: R1215TodayPlan, slim: Bool) -> R1215TodayPlan {
        guard slim else { return plan }
        let pulled: [R1215TodayItem] = plan.more.filter { item in
            if case .card(let c) = item { return noticeCards.contains(c) }
            return false
        }
        let rest: [R1215TodayItem] = plan.more.filter { !pulled.contains($0) }
        let frames: [R1215TodayPlan.Frame] = plan.frames.map { f in
            let kept: [R1215TodayItem] = f.items.filter { $0 != .more }
            return R1215TodayPlan.Frame(frame: f.frame, items: f.frame == .next ? kept + pulled : kept)
        }
        return R1215TodayPlan(frames: frames, more: rest)
    }

    /// 使い方の「歯車」の文（絞るときは奥にだけある）
    static func gearWhere(_ slim: Bool) -> String { slim ? "奥の右上の歯車" : "右上の歯車" }

    /// 奥の「ぜんぶ見る」の行に出す数（目次の行と「ほか」の行の合計）
    static func allCount(groups: [Int], rest: Int) -> Int { groups.reduce(0, +) + rest }

    /// 仕事の「もっと見る」の行の文
    static let workMoreDetail = "テストの進み・案件の地図・不具合・次の一手・会議の前・相手待ち・柱・仕事のまとめ・AI の理解"
}
