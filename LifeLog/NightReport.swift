import Foundation

/// 仕組みごとの効き目を数える帳（2026-11-06）。
/// 日ごとに「何をいくつやったか」だけを数える（会話の中身・人の名前は入れない）。35日分を `tally.json` に残し、
/// 自己点検とドライブの「診断」に、直近7日の合計と割合を出す。効いていない仕組みを、数を見て止めたり直したりするため。
enum Tally {
    private static let url = URL.applicationSupportDirectory.appendingPathComponent("tally.json")
    private static let lock = NSLock()
    nonisolated(unsafe) private static var cache: [String: [String: Int]]?

    private static func dayKey(_ date: Date) -> String {
        let c = Calendar.current.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }

    private static func loadLocked() -> [String: [String: Int]] {
        if let cache { return cache }
        let all = (try? Data(contentsOf: url)).flatMap { try? JSONDecoder().decode([String: [String: Int]].self, from: $0) } ?? [:]
        cache = all
        return all
    }

    /// 数を足す（どのスレッドからでもよい）
    static func add(_ name: String, _ count: Int = 1, at date: Date = .now) {
        guard count > 0 else { return }
        lock.lock()
        defer { lock.unlock() }
        var all = loadLocked()
        let day = dayKey(date)
        all[day, default: [:]][name, default: 0] += count
        // 31 の機能のどれかを使った数なら、その機能の数（feat.<slug>）にも足す（2026-11-24。s25 の 大2・K5。S25UFeatures）
        if let slug = S25UFeatures.slug(for: name) {
            all[day, default: [:]][S25UFeatures.tallyName(slug), default: 0] += count
        }
        // 35日より前は捨てる
        let oldest = dayKey(date.addingTimeInterval(-35 * 86400))
        all = all.filter { $0.key >= oldest }
        cache = all
        // 2026-11-16: 数を足すたびに 35 日分を書き直していた（区切り・行ごとに何回も呼ばれる）。読むのはアプリの中の写しなので、
        // ファイルには writeDelay 秒まとめて書く（落ちたら、失うのは数分の数だけ）
        if !writePending {
            writePending = true
            DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + writeDelay) { Tally.flush() }
        }
        // 動いた証拠の数なら、初めての日を35日で消えない帳に残す（FeatureProof.swift）
        FeatureProof.noticed(name, at: date)
    }

    private static let writeDelay: TimeInterval = 120
    nonisolated(unsafe) private static var writePending = false

    /// まとめて書くのを待たずに書く（アプリが裏に回ったときにも呼ぶ）
    static func flush() {
        lock.lock()
        defer { lock.unlock() }
        writePending = false
        guard let cache, let data = try? JSONEncoder().encode(cache) else { return }
        try? data.write(to: url, options: .atomic)
        WriteMeter.note("tally", data.count)  // 書き込みの多い所を測る（2026-11-22。s21 の 速5）
    }

    /// 直近の何日か（今日を含む）の合計
    static func sums(days: Int = 7, now: Date = .now) -> [String: Int] {
        lock.lock()
        defer { lock.unlock() }
        let oldest = dayKey(now.addingTimeInterval(-Double(days - 1) * 86400))
        var out: [String: Int] = [:]
        for (day, counts) in loadLocked() where day >= oldest {
            for (k, v) in counts { out[k, default: 0] += v }
        }
        return out
    }

    /// 日ごとの数（今日から count 日。家の PC に送る様子に使う。2026-11-07）
    static func days(_ count: Int = 2, now: Date = .now) -> [String: [String: Int]] {
        lock.lock()
        defer { lock.unlock() }
        let all = loadLocked()
        var out: [String: [String: Int]] = [:]
        for back in 0..<max(1, count) {
            let day = dayKey(now.addingTimeInterval(-Double(back) * 86400))
            if let counts = all[day] { out[day] = counts }
        }
        return out
    }

    /// テスト用に消す
    static func reset() {
        lock.lock()
        defer { lock.unlock() }
        cache = [:]
        try? FileManager.default.removeItem(at: url)
    }

    /// 自己点検の行（見出し・中身・良いか）。数が無い仕組みは出さない。
    static func report(_ s: [String: Int]) -> [(label: String, value: String, ok: Bool?)] {
        func n(_ k: String) -> Int { s[k] ?? 0 }
        func pct(_ a: Int, _ b: Int) -> String { b == 0 ? "" : "（\(Int((Double(a) / Double(b) * 100).rounded()))%）" }
        var rows: [(label: String, value: String, ok: Bool?)] = []
        if n("fix.proposed") > 0 {
            rows.append(("誤変換の直し", "直した行 \(n("fix.proposed"))・2つ目のモデルも合って使った \(n("fix.kept"))"
                + pct(n("fix.kept"), n("fix.proposed")) + "・合わず元のまま \(n("fix.dropped"))", nil))
        }
        let agreed = n("task.agreed"), alone = n("task.alone")
        if agreed + alone > 0 {
            rows.append(("頼まれごと", "2つのモデルが両方拾った \(agreed)" + pct(agreed, agreed + alone) + "・片方だけ \(alone)", nil))
        }
        if n("minutes.items") > 0 {
            rows.append(("議事録", "決まったこと・宿題 \(n("minutes.items"))・片方のモデルだけ（要確認）\(n("minutes.unsure"))", nil))
        }
        if n("second.ran") + n("second.skipped") > 0 {
            rows.append(("2つ目の言語モデル", "見比べた \(n("second.ran")) 回・使えなかった \(n("second.skipped")) 回（充電中でない・アプリを開いていない など）",
                         n("second.ran") > 0 ? nil : false))
        }
        if n("pc.speakerChecked") > 0 {
            let checked = n("pc.speakerChecked"), differ = n("pc.speakerDiffer")
            // 食い違いが3割を超えるなら、PC の話者モデルが日本語の声に合っていないかもしれない
            let tooMany = checked >= 20 && Double(differ) / Double(checked) > 0.3
            rows.append(("話者（PC で測り直し）", "測った行 \(checked)・食い違い \(differ)" + pct(differ, checked)
                + "・「直す」を押した \(n("pc.speakerAccepted"))・消した \(n("pc.speakerRejected"))"
                + (tooMany ? "・食い違いが多すぎる（モデルの相性が悪いかも）" : ""), checked >= 20 ? !tooMany : nil))
        }
        if n("pc.sceneChecked") > 0 {
            rows.append(("場面（PC と iPhone の多数決）", "聞いた会話 \(n("pc.sceneChecked"))・場面を決めた \(n("pc.sceneSet"))"
                + pct(n("pc.sceneSet"), n("pc.sceneChecked")), nil))
        }
        if n("pc.vadExtra") > 0 {
            rows.append(("声の区間（PC）", "iPhone が拾い漏らして PC が拾った所から増えた行 \(n("pc.vadExtra"))", nil))
        }
        if n("night.lines") > 0 {
            rows.append(("夜の聞き直し", "聞き直した行 \(n("night.lines"))・書き直した行 \(n("night.changed"))"
                + pct(n("night.changed"), n("night.lines")), nil))
        }
        if n("split.lines") > 0 {
            rows.append(("話者の替わり目で分けた行", "\(n("split.lines")) 行（PC の言葉ごとの時刻から）", nil))
        }
        if n("speakers.mixed") + n("speakers.crowdShort") > 0 {
            // 大勢の場で、何人もの声が1人分にまとめられたまとまり（2026-11-12。新しい人物Nにしなかった数）
            rows.append(("混ざった声", "人物Nにしなかったまとまり \(n("speakers.mixed"))（うち覚えている人にできた区間 \(n("speakers.mixedPartsKnown"))）"
                + "・大勢の場の短い声 \(n("speakers.crowdShort"))", nil))
        }
        if n("ground.checked") > 0 {
            rows.append(("言語モデルの書いたものの根拠", "確かめた \(n("ground.checked"))・根拠が見つからず外した要点 \(n("ground.dropped"))"
                + "・要確認にした項目 \(n("ground.flagged"))", nil))
        }
        if n("title.made") + n("title.failed") + n("title.filled") + n("title.fillFailed") > 0 {
            rows.append(("会話の見出し", "作れた \(n("title.made"))・作れなかった \(n("title.failed"))"
                + "・あとから付けた \(n("title.filled"))（付けようとして作れなかった回数 \(n("title.fillFailed"))）"
                + (n("llm.pcFallback") > 0 ? "・Groq が使えず家の PC の言語モデルで作った \(n("llm.pcFallback"))" : ""), nil))
        }
        if n("claude.ok") + n("claude.failed") + n("claude.capped") > 0 {
            // 家の PC を通して Claude に頼んだ言語モデルの仕事（2026-11-13。Claude.swift）。頼めなかった分は今までの順で作った
            let ok = n("claude.ok"), failed = n("claude.failed"), capped = n("claude.capped")
            let total = ok + failed + capped
            let good: Bool? = total >= 20 ? (Double(ok) / Double(total) >= 0.8) : nil
            let value: String = "作れた \(ok)" + pct(ok, total) + "（うち職場 \(n("claude.work"))）・頼めずほかで作った \(failed)"
                + (capped > 0 ? "・今月の上限で見送った \(capped)" : "")
                + (n("claude.cancelled") > 0 ? "・こちらで取りやめた \(n("claude.cancelled"))" : "")
            rows.append(("Claude（家の PC 経由）", value, good))
        }
        if n("talk.joined") + n("talk.split") > 0 {
            rows.append(("会話の区切りの手直し", "つないだ \(n("talk.joined"))・分けた \(n("talk.split"))", nil))
        }
        if n("talk.autoSplit") > 0 {
            // 見出しが無いまま1時間より長かった前の会話を、自動で分け直した（2026-11-09）
            rows.append(("長い会話の分け直し", "\(n("talk.autoSplit")) か所で分けた", nil))
        }
        if n("voice.tidyMerged") + n("voice.tidyForgot") + n("voice.tidySkipped") > 0 {
            // 名前の無い声の夜の整理（2026-11-09。Pipeline の tidyUnnamedVoices）
            rows.append(("名前の無い声の整理", "まとめた \(n("voice.tidyMerged"))・忘れた \(n("voice.tidyForgot"))"
                + (n("voice.tidySkipped") > 0 ? "・控えが無くて見送った \(n("voice.tidySkipped")) 回" : ""), nil))
        }
        if n("ask.dropped") > 0 {
            rows.append(("AI の質問で外したもの", "記録が変わらない質問 \(n("ask.dropped"))", nil))
        }
        if n("summary.todoDropped") > 0 {
            rows.append(("1日のまとめ", "「決まったこと」と同じで外した「やること」 \(n("summary.todoDropped"))", nil))
        }
        if n("watch.wake") > 0 {
            rows.append(("時計が iPhone のアプリを起こした", "\(n("watch.wake")) 回", nil))
        }
        if n("pcFirst.applied") + n("pcFirst.waitAudio") > 0 {
            // 時計の区切りを、音声が届く前に家の PC の答えから記録に入れた（版 10。PCFirst.swift）
            rows.append(("PC から先に記録に入れた", "\(n("pcFirst.applied")) 区切り・あとから届いた音声 \(n("pcFirst.audioLater"))"
                + "・あとから話者を付けた行 \(n("pcFirst.speakers"))・音声を待った \(n("pcFirst.waitAudio"))"
                + (n("pcFirst.speakersSkipped") > 0 ? "・話者を付けられなかった \(n("pcFirst.speakersSkipped"))" : ""), nil))
        }
        if n("othermic.lines") > 0 {
            rows.append(("もう1台のマイクの票", "\(n("othermic.lines")) 行（iPhone と時計の両方で録った時間）", nil))
        }
        if n("paid.lines") > 0 {
            rows.append(("有料の票（ElevenLabs）", "\(n("paid.lines")) 行・今月 \(Int(PaidVote.usedSeconds / 60)) 分", nil))
        }
        if n("bench.lines") > 0 {
            rows.append(("精度の物差しで測った行", "\(n("bench.lines")) 行", nil))
        }
        if n("personal.sent") + n("personal.refused") > 0 {
            // PC が受け付けなかった材料（声が短すぎる など）は、飛ばして先へ進む（2026-11-07）
            rows.append(("あなた向けのモデルの材料", "PC に渡した \(n("personal.sent")) 行"
                + (n("personal.refused") > 0 ? "・PC が受け付けなかった \(n("personal.refused")) 行" : ""), nil))
        }
        let reviewed = n("review.fixed") + n("review.ok") + n("review.skipped")
        if reviewed > 0 {
            // 毎朝の「聞いて直す」で答えた数（2026-11-07。ReviewNudge.swift）
            rows.append(("聞いて直す", "直した \(n("review.fixed"))・合っている \(n("review.ok"))・飛ばした \(n("review.skipped"))", nil))
        }
        // どのモデルどうしが合わないか（PC の版 5 から。近い順ではなく、合わない順に）
        let pairs = s.keys.filter { $0.hasPrefix("pair.") && $0.hasSuffix(".n") }.compactMap { key -> (String, Double)? in
            let name = String(key.dropFirst(5).dropLast(2))
            let count = n(key)
            guard count > 0 else { return nil }
            return (name, Double(n("pair." + name + ".s")) / 1000 / Double(count))
        }.sorted { $0.1 < $1.1 }
        if !pairs.isEmpty {
            rows.append(("モデルの組の読みの近さ", pairs.prefix(8).map { $0.0 + " " + String(format: "%.2f", $0.1) }.joined(separator: "・"),
                         nil))
        }
        let silent = s.keys.filter { $0.hasPrefix("silent.") }.sorted { n($0) > n($1) }
        if !silent.isEmpty {
            rows.append(("何も書かなかった行", silent.map { String($0.dropFirst(7)) + " \(n($0))" }.joined(separator: "・"), nil))
        }
        if n("budget.cloud") + n("budget.correct") > 0 {
            // 区切りが短いあいだ、1時間に使う回数の上限で見送った区切り（2026-11-07。ChunkBudget）
            rows.append(("1時間の上限で見送った（短めの区切り）", "クラウドの票 \(n("budget.cloud"))・誤変換の直し \(n("budget.correct"))", nil))
        }
        if n("night.asked") + n("budget.night") > 0 {
            // 夜の聞き直しで言語モデルに頼んだ回数（区切りをまとめて頼む）と、1晩の上限で次の夜に回した回数（2026-11-07。NightBudget）
            rows.append(("夜の聞き直しの言語モデル", "頼んだ \(n("night.asked")) 回・上限で次の夜へ \(n("budget.night")) 回", nil))
        }
        if n("learn.updated") > 0 {
            rows.append(("直した記録から学んだ", "値を合わせ直した \(n("learn.updated")) 回", nil))
        }
        rows += S79Report.rows(s)  // 追記 33 の分（数があるものだけ。2026-12-13。s79。S79Rules.swift）
        rows += workRows(s)
        return rows
    }

    // MARK: - 仕事の成績表（2026-11-10。数だけ。言葉や文は入らない）

    /// 仕事の会話の行・登録した言葉の先回り・登録した書き方で直した行。数が無ければ出さない。
    /// 「先回り」は、書いた行に出てきた登録の言葉のうち、その区切りを聞くときに渡した枠に入っていた割合
    /// （枠に入っていた言葉ほど正しく書かれやすいので、割合は高めに出る。効き目そのものは「精度の物差し」で見る）
    static func workRows(_ s: [String: Int]) -> [(label: String, value: String, ok: Bool?)] {
        func n(_ k: String) -> Int { s[k] ?? 0 }
        func rate(_ a: Int, _ b: Int) -> String { b == 0 ? "—" : "\(Int((Double(a) / Double(b) * 100).rounded()))%" }
        var rows: [(label: String, value: String, ok: Bool?)] = []
        if n("work.lines") > 0 {
            var text = "\(n("work.lines")) 行・自信の低い行 \(n("work.unsure"))（\(rate(n("work.unsure"), n("work.lines")))）"
            if n("other.lines") > 0 { text += "／仕事以外は \(rate(n("other.unsure"), n("other.lines")))" }
            rows.append(("仕事の会話の行", text, nil))
        }
        if n("reach.heard") > 0 {
            rows.append(("登録した言葉の先回り（仕事）", "出てきた \(n("reach.heard")) 回・渡した枠に入っていた \(rate(n("reach.in"), n("reach.heard")))"
                + "／登録の順のままなら \(rate(n("reach.inOld"), n("reach.heard")))", nil))
        }
        if n("wordfix.work") + n("wordfix.other") > 0 {
            rows.append(("登録した書き方で直した行", "仕事 \(n("wordfix.work"))・仕事以外 \(n("wordfix.other"))", nil))
        }
        return rows
    }

    /// 仕事の成績表を日ごとに（新しい日から）。仕事の行が無い日は出さない
    static func workCard(_ days: [String: [String: Int]]) -> [(label: String, value: String, ok: Bool?)] {
        var rows: [(label: String, value: String, ok: Bool?)] = []
        for day in days.keys.sorted(by: >) {
            let s = days[day] ?? [:]
            func n(_ k: String) -> Int { s[k] ?? 0 }
            func rate(_ a: Int, _ b: Int) -> String { b == 0 ? "—" : "\(Int((Double(a) / Double(b) * 100).rounded()))%" }
            guard n("work.lines") > 0 else { continue }
            var text = "\(n("work.lines")) 行・自信の低い行 \(rate(n("work.unsure"), n("work.lines")))"
            if n("other.lines") > 0 { text += "（仕事以外 \(rate(n("other.unsure"), n("other.lines")))）" }
            if n("reach.heard") > 0 {
                text += "・登録した言葉 \(n("reach.heard")) 回のうち枠の中 \(rate(n("reach.in"), n("reach.heard")))"
                    + "（登録の順なら \(rate(n("reach.inOld"), n("reach.heard")))）"
            }
            if n("wordfix.work") > 0 { text += "・登録した書き方で直した \(n("wordfix.work")) 行" }
            rows.append((day, text, nil))
        }
        return rows
    }
}
