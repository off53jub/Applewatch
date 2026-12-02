import CoreGraphics
import Foundation
import Vision

// s50（2026-12-02）仕事のまとめの写真の読み取りの続き。字の位置を使う。
// iPhone の文字読み（Vision）は、読んだ塊を位置も確からしさも使わずに改行でつないでいた（Pipeline.recognizeText）。
// 測った（12/1 の写真 5 枚・家の PC の文字読みで位置を取った）:
//  - 表の左の列（日付など）と右の列が別々の塊に分かれて読まれ、1 行が 2 行になっていた。
//    同じ高さの塊を左から 1 行につなぐと、手の書き起こしとよく合う行が 121 行中 70 → 80 行に増えた。
//  - 画面の飾りの字は、下の端（入力欄・AI の注意書き・その下のモニターの縁など）に集まっていた。
//    注意書きより下は、まとめの文ではない。
// 1) S50OCRLayout.arrange: 同じ高さの塊を左から 1 行につなぎ、上から並べる。注意書き（写真の下の方にあるとき）より下は落とす
// 2) S50OCRLayout.digestWords: 仕事でよく出る言葉（仕事タブの言葉・案件の名前）を文字読みに教える（Vision の customWords）

/// 読んだ塊 1 つ（位置は 0〜1・左上が原点）
struct S50OCRLine: Equatable, Sendable {
    var text: String
    /// 左の辺の中ほど
    var left: CGPoint
    /// 右の辺の中ほど
    var right: CGPoint
    /// 塊の高さ
    var height: CGFloat
    var confidence: Float = 1

    var minX: CGFloat { min(left.x, right.x) }
    var maxX: CGFloat { max(left.x, right.x) }

    /// 左右の中ほどを結んだ線を x まで伸ばしたときの高さ（写真が少し傾いていても同じ行を見分ける）
    func y(at x: CGFloat) -> CGFloat {
        let dx: CGFloat = right.x - left.x
        guard abs(dx) > 0.0001 else { return left.y }
        return left.y + (right.y - left.y) * (x - left.x) / dx
    }
}

extension S50OCRLine {
    /// Vision の塊から（Vision は左下が原点なので上下を返す）
    init?(_ o: VNRecognizedTextObservation) {
        guard let top = o.topCandidates(1).first else { return nil }
        func flip(_ p: CGPoint) -> CGPoint { CGPoint(x: p.x, y: 1 - p.y) }
        let tl: CGPoint = flip(o.topLeft), tr: CGPoint = flip(o.topRight)
        let bl: CGPoint = flip(o.bottomLeft), br: CGPoint = flip(o.bottomRight)
        self.init(text: top.string,
                  left: CGPoint(x: (tl.x + bl.x) / 2, y: (tl.y + bl.y) / 2),
                  right: CGPoint(x: (tr.x + br.x) / 2, y: (tr.y + br.y) / 2),
                  height: abs((bl.y - tl.y) + (br.y - tr.y)) / 2,
                  confidence: top.confidence)
    }
}

enum S50OCRLayout {
    /// 右の塊が、左の塊の終わりより少し左から始まってもよい幅（写真の幅に対して・仮）
    static let overlapX: CGFloat = 0.01
    /// 同じ行とみなす高さのずれ（塊の高さに対して・仮）
    static let rowTolerance: CGFloat = 0.5
    /// 注意書きより下を落とすのは、注意書きが写真のこの高さより下にあるときだけ（上の方にあるときは何もしない・仮）
    static let noticeFrom: CGFloat = 0.4
    /// 注意書き（Claude の入力欄の下の一文）
    static let notice: [String] = ["ClaudeはAIであり", "間違えることがあります"]
    /// 文字読みに教える言葉の数の上限（仮）
    static let maxWords = 100

    /// b が a の右にあって、同じ行か
    static func sameRow(_ a: S50OCRLine, _ b: S50OCRLine) -> Bool {
        guard b.minX >= a.maxX - overlapX else { return false }
        let h: CGFloat = min(a.height, b.height)
        guard h > 0 else { return false }
        return abs(a.y(at: b.left.x) - b.left.y) <= h * rowTolerance
    }

    static func isNotice(_ line: S50OCRLine) -> Bool {
        let k: String = S49OCR.key(line.text)
        return notice.contains { k.contains($0) }
    }

    /// 写真の下の方にある注意書きより下の塊を落とす（注意書きそのものは残す。飾りの行は S49OCR が落とす）
    static func cutBelowNotice(_ lines: [S50OCRLine]) -> [S50OCRLine] {
        guard let mark = lines.filter(isNotice).map(\.left.y).max(), mark >= noticeFrom else { return lines }
        return lines.filter { $0.left.y <= mark }
    }

    /// 塊を行に並べる（上から。同じ高さの塊は左から空白 1 つでつなぐ）
    static func rows(_ lines: [S50OCRLine]) -> [[S50OCRLine]] {
        let kept: [S50OCRLine] = cutBelowNotice(lines.filter { !$0.text.trimmingCharacters(in: .whitespaces).isEmpty })
        var rows: [[S50OCRLine]] = []
        for line in kept.sorted(by: { $0.left.y < $1.left.y }) {
            if let i = rows.firstIndex(where: { sameRow($0[$0.count - 1], line) }) {
                rows[i].append(line)
            } else if let i = rows.firstIndex(where: { sameRow(line, $0[0]) }) {
                rows[i].insert(line, at: 0)
            } else {
                rows.append([line])
            }
        }
        return rows.sorted { $0[0].left.y < $1[0].left.y }
    }

    static func arrange(_ lines: [S50OCRLine]) -> [String] {
        rows(lines).map { row in
            row.map { $0.text.trimmingCharacters(in: .whitespaces) }.joined(separator: " ")
        }
    }

    /// 1 枚ぶんの字（行ごとに改行）
    static func text(_ lines: [S50OCRLine]) -> String {
        arrange(lines).joined(separator: "\n")
    }

    /// 文字読みに教える言葉（仕事タブの言葉の確かなものから・案件の名前）。2〜20 字・空白なし・重なりなし
    static func words(terms: [S32ATerm], projects: [String]) -> [String] {
        let ordered: [String] = terms.filter(\.isFirm).map(\.term) + terms.filter { !$0.isFirm }.map(\.term) + projects
        var seen: Set<String> = []
        var out: [String] = []
        for raw in ordered {
            let w: String = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            guard (2...20).contains(w.count), !w.contains(where: { $0.isWhitespace }), seen.insert(w).inserted else { continue }
            out.append(w)
            if out.count >= maxWords { break }
        }
        return out
    }

    @MainActor
    static func digestWords() -> [String] {
        guard let board = S27WBook.shared.board else { return [] }
        return words(terms: board.know?.glossary ?? [], projects: board.projects.map(\.name))
    }
}
