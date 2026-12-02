import Foundation

// s49（2026-12-02）仕事のまとめの写真の読み取りを直す。
// 本人の言葉「アプリで読み込むと微妙に誤字る。あと関係ない文字まで読み込んでしまう」。
// 測った（12/1 の写真 5 枚・119 行）: 家の PC で Claude が読み直した版（s35）は 110 行が一字違わず、画面の飾りの字は 0。
// iPhone の文字読み（Vision）の版は、入力欄・AI の注意書き・モデル名・つながらない知らせ・モニターの字などが 1 日 20 行ほど混ざっていた。
// ところが Claude の版は家の PC にしか入らず、アプリの帳（記録・探す・頼まれごと）は iPhone の版のままだった。
// 1) S49OCR.dropChrome: iPhone で読んだ字から、画面の飾りの行を落とす（読んだ直後。写真ごと）
// 2) S49OCR.join: 写真どうしで重なって写った行を 1 回にする（飾りを落としてから比べるので、前より重なりが見つかる）
// 3) WorkDigest.applyFixes: K2 の digest_fix（Claude の版）が届いたら、同じ id の「写真から」のまとめの文を入れ替える
//    （宿題のタスクは足し直さない。形の読めない文には替えない）

/// K2 の digest_fix の 1 件（母艦 scripts/s49lib.py）
struct S49DigestFix: Decodable, Equatable, Sendable {
    var id: String
    var day: String
    var text: String
    /// s50: 帳に同じ id が無く、その日のまとめも無いときは足してよい（チャットで渡された写真を家で書き起こした版。省ける）
    var add: Bool = false

    enum CodingKeys: String, CodingKey { case id, day, text, add }

    init(id: String, day: String, text: String, add: Bool = false) {
        self.id = id
        self.day = day
        self.text = text
        self.add = add
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        day = (try? c.decodeIfPresent(String.self, forKey: .day)) ?? ""
        text = try c.decode(String.self, forKey: .text)
        add = (try? c.decodeIfPresent(Bool.self, forKey: .add)) ?? false
    }
}

enum S49OCR {
    /// 行まるごとが画面の飾りのもの（空白を除き、幅をそろえて比べる）
    static let exact: Set<String> = ["返信", "自動", "検索", "Q検索", "DELL", "圧縮された会話", "↵", "↓", "+"]
    /// 含んでいたら飾りの行（ふつうの文には出ない並び）
    static let contains: [String] = ["ClaudeはAIであり", "間違えることがあります", "接続できません", "再試行まで", "圧縮された会話"]
    /// 正規表現（空白を除いた形に当てる）
    static let patterns: [String] = [
        #"^(Sonnet|Opus|Haiku|Fable)[0-9]"#,                // 入力欄の下のモデル名（「Sonnet 5.5 自動」）
        #"^「[^」]{1,40}」を使用しました"#,                       // 道具を使った印（「Microsoft 365」を使用しました、2件失敗）
    ]

    /// 比べる形: 全角の英数・記号（！〜～）だけ半角にし、空白を除く（かな・「」・（）はそのまま）
    static func key(_ line: String) -> String {
        var out = String.UnicodeScalarView()
        for s in line.unicodeScalars {
            if s.properties.isWhitespace { continue }
            if (0xFF01...0xFF5E).contains(s.value), let half = Unicode.Scalar(s.value - 0xFEE0) {
                out.append(half)
            } else {
                out.append(s)
            }
        }
        return String(out)
    }

    /// 飾りの行か
    static func isChrome(_ line: String) -> Bool {
        let k: String = key(line)
        if k.isEmpty { return false }
        if exact.contains(k) { return true }
        if contains.contains(where: { k.contains($0) }) { return true }
        for p in patterns where k.range(of: p, options: .regularExpression) != nil { return true }
        // 字・かな・数字の無い 2 字までの行（アイコンの読み違い「Q」「+ ˇ」など）。「・」だけの行も
        let body: String = k.filter { !WorkDigestParser.bullets.contains($0) }
        if body.isEmpty { return true }
        if body.count <= 2, !body.contains(where: { $0.isNumber || isJapanese($0) }) { return true }
        return false
    }

    static func isJapanese(_ c: Character) -> Bool {
        c.unicodeScalars.contains { s in
            (0x3040...0x30FF).contains(s.value) || (0x4E00...0x9FFF).contains(s.value) || (0x3400...0x4DBF).contains(s.value)
        }
    }

    /// 1 枚ぶんの字から飾りの行を落とす
    static func dropChrome(_ text: String) -> String {
        text.components(separatedBy: .newlines).filter { !isChrome($0) }.joined(separator: "\n")
    }

    /// 何枚かの字をつなぐ。飾りを落としてから、前の写真の終わりと重なる行を 1 回にする。
    /// 続きの重なり（S34APhotoRules.overlap）に加えて、新しい写真の始めの 15 行のうち、前の写真の終わりの 30 行にある行（6 字以上）も落とす
    /// （iPhone の読み違いで続きの重なりが切れても、同じに読めた行は落ちる）
    static func join(_ texts: [String]) -> String {
        var out: [String] = []
        for text in texts {
            let lines: [String] = dropChrome(text).components(separatedBy: .newlines)
                .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            guard !out.isEmpty else {
                out = lines
                continue
            }
            let k: Int = S34APhotoRules.overlap(out, lines)
            let tail: Set<String> = Set(out.suffix(30).map(key).filter { $0.count >= 6 })
            for (i, line) in lines.dropFirst(k).enumerated() {
                if i < 15, tail.contains(key(line)) { continue }
                out.append(line)
            }
        }
        return out.joined(separator: "\n")
    }
}

extension WorkDigest {
    /// s49: 届いた文を、入れ替える形に。空の文・形の読めない文（見出しが見つからない）は使わない
    static func replacements(_ fixes: [S49DigestFix], now: Date) -> [Replacement] {
        fixes.compactMap { fix in
            let cleaned: String = WorkDigestParser.clean(fix.text)
            guard !cleaned.isEmpty else { return nil }
            let parsed = WorkDigestParser.parse(cleaned, today: now)
            guard parsed.found else { return nil }
            return Replacement(id: fix.id, text: cleaned, sections: parsed.sections, day: fix.day, add: fix.add)
        }
    }

    /// s49: 家の PC で Claude が読み直した文に入れ替える。同じ id（大文字小文字は無視）の「写真から」のものだけ。入れ替えた数
    /// s50: add のもの（チャットで渡された写真の書き起こし）は、同じ id もその日のまとめも無く、消したことも無ければ足す（宿題のタスクは足さない）
    @discardableResult
    func applyFixes(_ fixes: [S49DigestFix], now: Date = .now) -> Int {
        guard !fixes.isEmpty else { return 0 }
        return replaceTexts(Self.replacements(fixes, now: now), now: now)
    }
}
