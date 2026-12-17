import Foundation

// 2026-12-17: 見る所を絞る（本人「画面や機能が多すぎてどこ見ればいいか分からない」）。
// 11/17〜12/17 の開いた数: 1,048 回のうち半分以上が 今日・設定・タスク・人・確かめる。数える画面 100 のうち、開いたのは 55。
// 消した画面は無い。奥へ下げるだけ。奥の「見る所を絞る」を切ると前の形に戻る（初めはオン）。
// - 今日: 「ほかのカード」の行を今日から外し、中身は奥の「今日のほかのカード」へ
// - 仕事: 上は 帯・状況（今日の一手）・自分のタスク。ほかは「もっと見る」の先へ
// - 人: 人のページを根にし、声の名前付け・整理は「声の整理」の先へ
// - 奥: よく開くもの・前の入口・今日のほかのカード・「ぜんぶ見る」だけ。目次の全部は「ぜんぶ見る」の先へ
// - 設定: 歯車は奥にだけ。点検の「いま本人がすること」は今日に出ているので、設定からは外す
// テストは LifeLogTests/R1217SlimTests.swift。

enum R1217Slim {
    static let key = "r1217.slim"

    /// いまオンか（初めはオン）
    static var on: Bool {
        let d = UserDefaults.standard
        return active(d.object(forKey: key) as? Bool ?? true, tabs: d.object(forKey: S36ATabs.onKey) as? Bool ?? true)
    }

    /// 絞るのは、下の入口が 4 つ＋奥のときだけ（前の 5 つのときは奥が無く、外したものへ行けなくなる）
    static func active(_ slim: Bool, tabs: Bool) -> Bool { slim && tabs }

    /// 右上の歯車を出すか（絞るときは奥にだけ）
    static func showsGear(slim: Bool, deep: Bool) -> Bool { !slim || deep }

    /// 今日の枠。絞るときは「ほかのカード」の行を外す（中身の more はそのまま残し、奥の「今日のほかのカード」で見せる）
    static func todayPlan(_ plan: R1215TodayPlan, slim: Bool) -> R1215TodayPlan {
        guard slim else { return plan }
        let frames = plan.frames.map { R1215TodayPlan.Frame(frame: $0.frame, items: $0.items.filter { $0 != .more }) }
        return R1215TodayPlan(frames: frames, more: plan.more)
    }

    /// 設定の段。絞るときは点検の「いま本人がすること」を外す（今日の「本人の対応が要ること」と同じ物）
    static func settingsBlocks(_ blocks: [R1215Settings.Block], slim: Bool) -> [R1215Settings.Block] {
        slim ? blocks.filter { $0 != .actNow } : blocks
    }

    /// 奥の「ぜんぶ見る」の行に出す数（目次の行と「ほか」の行の合計）
    static func allCount(groups: [Int], rest: Int) -> Int { groups.reduce(0, +) + rest }

    /// 仕事の「もっと見る」の行の文
    static let workMoreDetail = "テストの進み・案件の地図・不具合・次の一手・会議の前・相手待ち・柱・仕事のまとめ・AI の理解"
}
