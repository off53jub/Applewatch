import Foundation

/// 機械の直しのうち、かえって悪くなる型を止める（2026-12-25。docs/correction-guard.md）。
/// PLAUD の文と前後の行ごと並べて数えたら、次の 3 つが悪くしていた:
/// 1. 夜の聞き直しが、となりの行の分までまとめて 1 行に書き込む（同じ文が二重になり、元の言葉が消える）
/// 2. 言語モデルが、音の手がかりの無い言葉を足す・かなを別のかなや漢字に書き換える
/// 3. 登録した書き方が、ほかの英単語の途中にも当たる
enum CorrectionGuard {
    // MARK: - 登録した書き方

    /// 「間違えやすい書き方」を正しい書き方に置き換える。端が英字・数字の言葉は、ほかの英単語の途中には当てない
    nonisolated static func replacing(_ text: String, wrong: String, right: String) -> String {
        guard let first = wrong.first, let last = wrong.last else { return text }
        let headBound = isLatin(first), tailBound = isLatin(last)
        guard headBound || tailBound else { return text.replacingOccurrences(of: wrong, with: right) }
        var out = ""
        var rest = text.startIndex
        while rest < text.endIndex, let found = text.range(of: wrong, range: rest..<text.endIndex) {
            let before: Character? = found.lowerBound > text.startIndex ? text[text.index(before: found.lowerBound)] : nil
            let after: Character? = found.upperBound < text.endIndex ? text[found.upperBound] : nil
            let inside = (headBound && (before.map(isLatin) ?? false)) || (tailBound && (after.map(isLatin) ?? false))
            out += text[rest..<found.lowerBound]
            out += inside ? wrong : right
            rest = found.upperBound
        }
        out += text[rest...]
        return out
    }

    nonisolated private static func isLatin(_ c: Character) -> Bool { c.isASCII && (c.isLetter || c.isNumber) }

    // MARK: - 夜の聞き直し

    /// これより長くなる書き換えは使わない（となりの行の分まで入っていることが多い。23 区切りのうち 21 で悪くなった。仮）
    nonisolated static let nightGrowth = 20
    /// となりの行と、これだけ続けて同じ字があれば、となりの行の分まで入っているとみなす（仮）
    nonisolated static let sharedRun = 10

    /// 夜の聞き直しで書き換えた文が、となりの行の分まで含んでいるか。others は同じ区切りのほかの行の文。
    /// 聞き直した文は始まりの時刻だけで行に当てるので、次の行の時間まで続く長い文も、手前の行に全部入ってしまう
    nonisolated static func spills(old: String, new: String, others: [String]) -> Bool {
        let a = plain(old), b = plain(new)
        if b.count - a.count >= nightGrowth { return true }
        let fresh = runs(b).subtracting(runs(a))
        guard !fresh.isEmpty else { return false }
        return others.contains { !fresh.isDisjoint(with: runs(plain($0))) }
    }

    nonisolated private static func runs(_ text: [Character]) -> Set<String> {
        guard text.count >= sharedRun else { return [] }
        return Set((0...(text.count - sharedRun)).map { String(text[$0..<($0 + sharedRun)]) })
    }

    // MARK: - 言語モデルの直し

    /// 言語モデルの直しのうち、音の手がかりが無いもの（わけ。使ってよければ nil）。
    /// - adds: 言葉を足しただけ（よくした 35・悪くした 66）
    /// - kana: かなを別のかなや漢字にした・漢字をかなにした（よくした 52・悪くした 89）。
    ///   漢字を別の漢字に・カタカナ・英字・数字の直しは、よくすることが多いので止めない
    nonisolated static func baseless(original: String, fixed: String) -> String? {
        guard let (gone, added) = leftover(plain(original), plain(fixed)), !added.isEmpty else { return nil }
        if gone.isEmpty { return "adds" }
        if (gone + added).contains(where: isHard) { return nil }
        return gone.contains(where: isKanji) && added.contains(where: isKanji) ? nil : "kana"
    }

    /// ほかの音声認識も、直した文とほぼ同じに聞いているか（alternatives は「 ／ 」で区切った文）
    nonisolated static func isHeard(_ fixed: String, alternatives: String?) -> Bool {
        guard let alternatives, !alternatives.isEmpty else { return false }
        return alternatives.components(separatedBy: " ／ ").contains { MultiModel.similarity(fixed, $0) >= 0.8 }
    }

    /// 2 つの文の、そろわない字（前だけにある字・あとだけにある字）。長すぎる行は調べない（nil）
    nonisolated static func leftover(_ a: [Character], _ b: [Character]) -> (gone: [Character], added: [Character])? {
        guard a.count * b.count <= 250_000 else { return nil }
        let width = b.count + 1
        // same[i * width + j]: a の i 字目から・b の j 字目からの、いちばん長くそろう字の数
        var same = [Int32](repeating: 0, count: (a.count + 1) * width)
        for i in stride(from: a.count - 1, through: 0, by: -1) {
            for j in stride(from: b.count - 1, through: 0, by: -1) {
                same[i * width + j] = a[i] == b[j] ? same[(i + 1) * width + j + 1] + 1
                    : max(same[(i + 1) * width + j], same[i * width + j + 1])
            }
        }
        var gone: [Character] = [], added: [Character] = []
        var i = 0, j = 0
        while i < a.count, j < b.count {
            if a[i] == b[j] {
                i += 1
                j += 1
            } else if same[(i + 1) * width + j] >= same[i * width + j + 1] {
                gone.append(a[i])
                i += 1
            } else {
                added.append(b[j])
                j += 1
            }
        }
        return (gone + a[i...], added + b[j...])
    }

    /// 句読点・空白・記号を除き、全角・半角と大文字・小文字をそろえた字の並び
    nonisolated static func plain(_ text: String) -> [Character] {
        text.precomposedStringWithCompatibilityMapping.lowercased().filter { $0.isLetter || $0.isNumber }
    }

    /// 数字・カタカナ・英字
    nonisolated private static func isHard(_ c: Character) -> Bool {
        guard let v = c.unicodeScalars.first?.value else { return false }
        return (0x30...0x39).contains(v) || (0x61...0x7A).contains(v) || (0x30A1...0x30FA).contains(v)
    }

    nonisolated private static func isKanji(_ c: Character) -> Bool {
        guard let v = c.unicodeScalars.first?.value else { return false }
        return (0x4E00...0x9FA5).contains(v) || v == 0x3005
    }
}
