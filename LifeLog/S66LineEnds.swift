import Foundation

/// s66（2026-12-08。docs/s66-voice-ends.md）: 記録の行の終わり（ConversationLog.Line.end）を、書く道ごとに必ず入れる。
///
/// 前は PC の多数決をそのまま使えた行（Pipeline.transcribe・applyPCFirst の knownEnds）にだけ end を書いていた。
/// 端末内・iPhone の Haas-ja・クラウド・騒がしい所の補い（pcLines を nil に戻す）・PC が 1 モデルのとき・PC から先に入れた
/// 時計の区切り（1 モデル）の行には end が無く、家の PC はその行の声の特徴を取れなかった（2026-12-01〜07 の声の行の 55%）。
/// PC の多数決の終わり（knownEnds）は今までどおり先に使い、無い行だけここで決める。決め方（上から先に当たったもの）:
/// 1. 文字起こしの区切りの終わり（PC の行の end・端末内の言い終わり）。次の行の始まりを越えない
/// 2. その行の始まりを含む声の区間（VAD）の終わり。次の行の始まりを越えない
/// 3. 始まり＋文字数÷4.5＋0.3 秒と次の行の始まりの短いほう（家の PC の voices.guess_end と同じ）
enum S66LineEnds {
    static let charsPerSecond = 4.5
    static let pad: TimeInterval = 0.3
    /// これより短い終わり（始まりからの秒）は使わない（区切りの終わりが始まりと同じ・逆さまなど）
    static let minLength: TimeInterval = 0.05

    /// offsets: 行の始まり（fillOffsets のあと）。known: 文字起こしの区切りの終わり（分からなければ nil。数が違えば使わない）。
    /// voice: 声の区間（VAD。無ければ nil）。返すのは行ごとの終わり（小数 2 けた）
    static func ends(offsets: [TimeInterval], known: [TimeInterval?], texts: [String],
                     voice: [(start: TimeInterval, end: TimeInterval)]?, duration: TimeInterval) -> [TimeInterval] {
        offsets.indices.map { i in
            let start = offsets[i]
            let next = nextStart(after: i, in: offsets) ?? max(duration, start)
            let cap = next > start + minLength ? next : .infinity
            if known.count == offsets.count, let end = known[i], end > start + minLength {
                return round2(min(end, cap))
            }
            if let voice, let span = voice.first(where: { $0.start - 0.3 <= start && start < $0.end }),
               min(span.end, cap) > start + minLength {
                return round2(min(span.end, cap))
            }
            let chars = Double(i < texts.count ? texts[i].filter { !$0.isWhitespace }.count : 0)
            return round2(min(start + chars / charsPerSecond + pad, cap))
        }
    }

    /// 同じ区切りの、この行より後に始まる行のうち、いちばん早い始まり
    static func nextStart(after i: Int, in offsets: [TimeInterval]) -> TimeInterval? {
        offsets.indices.filter { $0 != i && offsets[$0] > offsets[i] + 0.005 }.map { offsets[$0] }.min()
    }

    /// 行を並べ直した（騒がしい所の補いで、ほかの聞き取りの行を足した）とき、前の行の終わりを始まりの同じ行に移す
    static func carry(oldOffsets: [TimeInterval?], oldEnds: [TimeInterval?], to newOffsets: [TimeInterval?]) -> [TimeInterval?] {
        newOffsets.map { offset in
            guard let offset else { return nil }
            guard let k = oldOffsets.indices.first(where: { k in
                k < oldEnds.count && oldOffsets[k].map { abs($0 - offset) < 0.005 } == true
            }) else { return nil }
            return oldEnds[k]
        }
    }

    static func round2(_ value: TimeInterval) -> TimeInterval { (value * 100).rounded() / 100 }
}
