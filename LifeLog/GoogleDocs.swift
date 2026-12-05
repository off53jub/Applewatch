import Foundation
import GoogleSignIn
import UIKit

/// Google ドライブの「LifeLog」フォルダに、日付ごとの Google ドキュメントを作って追記する。
/// スコープは drive.file（このアプリが作ったファイルだけに触れる）。
@MainActor
final class GoogleDocs {
    static let scope = "https://www.googleapis.com/auth/drive.file"
    static let folderName = "LifeLog"

    private let defaults = UserDefaults.standard

    var signedInEmail: String? { GIDSignIn.sharedInstance.currentUser?.profile?.email }

    func restore() async {
        _ = try? await GIDSignIn.sharedInstance.restorePreviousSignIn()
    }

    func signIn() async throws {
        guard let root = UIApplication.shared.connectedScenes
            .compactMap({ ($0 as? UIWindowScene)?.keyWindow?.rootViewController }).first else { return }
        _ = try await GIDSignIn.sharedInstance.signIn(
            withPresenting: root, hint: nil, additionalScopes: [Self.scope])
    }

    func signOut() {
        GIDSignIn.sharedInstance.signOut()
        defaults.removeObject(forKey: "folderId")
        defaults.removeObject(forKey: "syncFolder")
        for key in defaults.dictionaryRepresentation().keys where key.hasPrefix("doc-") || key.hasPrefix("audioFolder") || key.hasPrefix("driveStamp-")
            || key.hasPrefix("subfolder-") {
            defaults.removeObject(forKey: key)
        }
    }

    /// 日付（例: 2026-10-16）のドキュメントの末尾に text を足す。
    func append(_ text: String, day: String) async throws {
        let docId = try await documentId(for: day)
        let body: [String: Any] = ["requests": [
            ["insertText": ["endOfSegmentLocation": [:], "text": text]],
        ]]
        _ = try await request("POST", "https://docs.googleapis.com/v1/documents/\(docId):batchUpdate", json: body)
    }

    /// 次に追記する文字が入る位置（ドキュメントは必ず空の段落で終わるので、その手前）。
    func endIndex(day: String) async throws -> Int {
        let docId = try await documentId(for: day)
        let doc = try await request("GET", "https://docs.googleapis.com/v1/documents/\(docId)?fields=body.content(endIndex)")
        let content = (doc["body"] as? [String: Any])?["content"] as? [[String: Any]] ?? []
        let last = content.last?["endIndex"] as? Int ?? 2
        return max(1, last - 1)
    }

    /// 段落の頭（index）に、見出し1行と本文を差し込む。index は UTF-16 で数えた位置。
    /// before は、見出しの次に来る行（会話の最初の行）の文字。ほかの端末が同じドキュメントに書いたり、行を消したりして
    /// 位置がずれていても、その行を探して頭に差し込む。見つからなければ index の位置。
    func insert(heading: String, body: String, at index: Int, before anchor: String? = nil,
                style: String, day: String) async throws {
        let docId = try await documentId(for: day)
        var at = min(index, try await endIndex(day: day))
        if let anchor, !anchor.isEmpty {
            let found = try await paragraphs(docId: docId).filter { $0.text == anchor }
            // 同じ文字の段落が複数あれば、記憶している位置にいちばん近いもの
            if let best = found.min(by: { abs($0.start - index) < abs($1.start - index) }) { at = best.start }
        }
        let headingLength = (heading + "\n").utf16.count
        var requests: [[String: Any]] = [
            ["insertText": ["location": ["index": at], "text": heading + "\n" + body]],
            ["updateParagraphStyle": [
                "range": ["startIndex": at, "endIndex": at + headingLength],
                "paragraphStyle": ["namedStyleType": style],
                "fields": "namedStyleType",
            ]],
        ]
        if !body.isEmpty {
            // 差し込んだ先が見出しだと本文も見出しになるので、本文は普通の文字に戻す
            requests.append(["updateParagraphStyle": [
                "range": ["startIndex": at + headingLength, "endIndex": at + headingLength + body.utf16.count],
                "paragraphStyle": ["namedStyleType": "NORMAL_TEXT"],
                "fields": "namedStyleType",
            ]])
        }
        _ = try await request("POST", "https://docs.googleapis.com/v1/documents/\(docId):batchUpdate",
                              json: ["requests": requests])
    }

    /// 名前 name のドキュメントの中身を、まるごと書き換える（このアプリが作った案内や索引のドキュメント用。日ごとの記録には使わない）。
    /// paragraphs は段落の文字（改行なし）と、見出しの種類（"HEADING_1" など。nil なら普通の文字）。
    ///
    /// 2026-11-05・11-06 に「わかったこと帳」で「deleteContentRange: Index 4402 must be less than the end index of the
    /// referenced segment, 2266」が出ていた。終わりの位置（4403）を読んでから消すまでのあいだに、同じドキュメントの
    /// 書き直しがもう1つ走って中身を短くしていた（答えるたびに書き直しを始めるので、続けて答えると重なる）。
    /// そこで、同じドキュメントの書き直しは1つずつ順に行い、それでも位置が合わなければ、読み直して1回だけやり直す。
    ///
    /// 2026-11-16（強化案 83）: 前に書いた中身と同じなら書かない（skipIfSame。印は名前ごとに覚える）。
    func overwrite(_ paragraphs: [(text: String, style: String?)], name: String, skipIfSame: Bool = true) async throws {
        let stampKey = "driveStamp-doc-" + name
        let stamp = DriveStamp.digest(paragraphs)
        // 同じ名前の書き直しが途中なら比べない（途中の分が違う中身で終わるかもしれない）
        if skipIfSame, overwriting[name] == nil, defaults.string(forKey: stampKey) == stamp {
            Tally.add("drive.skipSame")
            return
        }
        let previous = overwriting[name]
        let task = Task<Void, Error> { [weak self] in
            // 前の書き直しが終わるまで待つ（うまくいかなくても待つだけ）
            _ = await previous?.result
            guard let self else { return }
            try await self.overwriteNow(paragraphs, name: name)
        }
        overwriting[name] = task
        defer { if overwriting[name] == task { overwriting[name] = nil } }
        try await task.value
        defaults.set(stamp, forKey: stampKey)
    }

    /// 書き直している途中のドキュメント（名前ごと）
    private var overwriting: [String: Task<Void, Error>] = [:]

    private func overwriteNow(_ paragraphs: [(text: String, style: String?)], name: String) async throws {
        let docId = try await documentId(for: name)
        do {
            let requests = Self.overwriteRequests(paragraphs, segmentEnd: try await segmentEnd(docId: docId))
            guard !requests.isEmpty else { return }
            _ = try await request("POST", "https://docs.googleapis.com/v1/documents/\(docId):batchUpdate",
                                  json: ["requests": requests])
        } catch GoogleError.http(400, let body) where Self.isStaleRange(body) {
            // ほかの書き直し（ドライブの画面で直したなど）で長さが変わっていた。読み直して1回だけやり直す
            let requests = Self.overwriteRequests(paragraphs, segmentEnd: try await segmentEnd(docId: docId))
            guard !requests.isEmpty else { return }
            _ = try await request("POST", "https://docs.googleapis.com/v1/documents/\(docId):batchUpdate",
                                  json: ["requests": requests])
        }
    }

    /// 本文の終わりの位置（いちばん後ろの段落の endIndex。ドキュメントは必ず改行で終わり、その改行の次の位置）
    private func segmentEnd(docId: String) async throws -> Int {
        let doc = try await request("GET", "https://docs.googleapis.com/v1/documents/\(docId)?fields=body.content(endIndex)")
        let content = (doc["body"] as? [String: Any])?["content"] as? [[String: Any]] ?? []
        return content.last?["endIndex"] as? Int ?? 2
    }

    /// 書いた位置が、読んだあとで変わっていたときの答え（400 の本文）
    nonisolated static func isStaleRange(_ body: String) -> Bool {
        body.contains("end index of the referenced segment")
    }

    /// まるごと書き換える頼みごと。segmentEnd は本文の終わりの位置（いちばん後ろの段落の endIndex）。
    /// - 本文の最後の改行は消せないので、消すのは 1 から segmentEnd - 1 の手前まで（何も無ければ消さない）
    /// - 新しい中身は 1 に差し込む。差し込んだ中身の最後の改行のあとに、元の最後の改行（空の段落）が残る
    /// - 中身が空なら、消すだけ
    nonisolated static func overwriteRequests(_ paragraphs: [(text: String, style: String?)], segmentEnd: Int) -> [[String: Any]] {
        let text = paragraphs.map { $0.text + "\n" }.joined()
        var requests: [[String: Any]] = []
        let deleteEnd = segmentEnd - 1
        if deleteEnd > 1 {
            requests.append(["deleteContentRange": ["range": ["startIndex": 1, "endIndex": deleteEnd]]])
        }
        guard !text.isEmpty else { return requests }
        requests.append(["insertText": ["location": ["index": 1], "text": text]])
        requests.append(["updateParagraphStyle": [
            "range": ["startIndex": 1, "endIndex": 1 + text.utf16.count],
            "paragraphStyle": ["namedStyleType": "NORMAL_TEXT"],
            "fields": "namedStyleType",
        ]])
        var at = 1
        for p in paragraphs {
            let length = (p.text + "\n").utf16.count
            if let style = p.style {
                requests.append(["updateParagraphStyle": [
                    "range": ["startIndex": at, "endIndex": at + length],
                    "paragraphStyle": ["namedStyleType": style],
                    "fields": "namedStyleType",
                ]])
            }
            at += length
        }
        return requests
    }

    /// その日のドキュメントの、前の版の文字（新しい版から順に、多くても limit 個）。
    /// Google ドキュメントの「版の履歴」から、書き出し（text/plain）で取ってくる。今の版は除く。
    func pastVersions(day: String, limit: Int) async throws -> [String] {
        let docId = try await documentId(for: day)
        let list = try await request("GET", "https://www.googleapis.com/drive/v3/files/\(docId)/revisions"
                                     + "?pageSize=1000&fields=revisions(id,modifiedTime,exportLinks)")
        let revisions = (list["revisions"] as? [[String: Any]] ?? [])
            .sorted { ($0["modifiedTime"] as? String ?? "") > ($1["modifiedTime"] as? String ?? "") }
            .dropFirst()
        var texts: [String] = []
        for revision in revisions.prefix(limit) {
            guard let links = revision["exportLinks"] as? [String: String], let link = links["text/plain"] else { continue }
            let req = try await authorized("GET", link)
            guard let result = try? await send(req), let text = String(data: result.0, encoding: .utf8) else { continue }
            texts.append(text)
        }
        return texts
    }

    /// 本文の段落。text は段落の終わりの改行を除いた中身。index は UTF-16 で数えた位置。
    private struct Paragraph {
        let start: Int
        let end: Int
        let text: String
    }

    private func paragraphs(docId: String) async throws -> [Paragraph] {
        let fields = "body.content(startIndex,endIndex,paragraph(elements(textRun(content))))"
        let doc = try await request("GET", "https://docs.googleapis.com/v1/documents/\(docId)?fields=\(fields)")
        let content = (doc["body"] as? [String: Any])?["content"] as? [[String: Any]] ?? []
        return content.compactMap { item in
            guard let paragraph = item["paragraph"] as? [String: Any],
                  let start = item["startIndex"] as? Int, let end = item["endIndex"] as? Int else { return nil }
            let elements = paragraph["elements"] as? [[String: Any]] ?? []
            var text = elements.compactMap { ($0["textRun"] as? [String: Any])?["content"] as? String }.joined()
            if text.hasSuffix("\n") { text.removeLast() }
            return Paragraph(start: start, end: end, text: text)
        }
    }

    private static let timeLine = try! NSRegularExpression(pattern: #"^\d{2}:\d{2}:\d{2}  "#)

    private static func isTimeLine(_ text: String) -> Bool {
        timeLine.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) != nil
    }

    /// 中身が lines のどれかと同じ段落を、行ごと消す（同じ行が2つあれば2つまで）。
    /// headings の見出しは、そのすぐ下の「・」の要点ごと消す。
    /// 文字起こしの行のすぐ下にある空の段落（前に中身だけ消した名残）も詰める。消した範囲を返す。
    func deleteParagraphs(_ lines: [String], headings: [String] = [], day: String) async throws -> [Range<Int>] {
        let docId = try await documentId(for: day)
        let paragraphs = try await paragraphs(docId: docId)
        var remaining: [String: Int] = [:]
        for line in lines { remaining[line, default: 0] += 1 }
        let headingSet = Set(headings)
        var ranges: [Range<Int>] = []
        var lastText = ""
        var inHeading = false
        // 最後の段落はドキュメントの終わりなので消せない
        for p in paragraphs.dropLast() {
            var drop = false
            if let n = remaining[p.text], n > 0 {
                remaining[p.text] = n - 1
                drop = true
                inHeading = false
            } else if headingSet.contains(p.text) {
                drop = true
                inHeading = true
            } else if inHeading && p.text.hasPrefix("・") {
                drop = true
            } else if p.text.isEmpty && Self.isTimeLine(lastText) {
                drop = true
                inHeading = false
            } else {
                inHeading = false
            }
            if !p.text.isEmpty { lastText = p.text }
            guard drop else { continue }
            if let last = ranges.last, last.upperBound == p.start {
                ranges[ranges.count - 1] = last.lowerBound..<p.end
            } else {
                ranges.append(p.start..<p.end)
            }
        }
        // 後ろから消せば、前の位置はずれない
        let requests: [[String: Any]] = ranges.reversed().map { range in
            ["deleteContentRange": ["range": ["startIndex": range.lowerBound, "endIndex": range.upperBound]]]
        }
        for start in stride(from: 0, to: requests.count, by: 200) {
            _ = try await request("POST", "https://docs.googleapis.com/v1/documents/\(docId):batchUpdate",
                                  json: ["requests": Array(requests[start..<min(requests.count, start + 200)])])
        }
        return ranges
    }

    /// 会話の見出し（「14:05〜14:40　…」）
    private static let conversationHeading = try! NSRegularExpression(pattern: #"^\d{1,2}:\d{2}〜\d{1,2}:\d{2}"#)

    /// 先頭の「1日のまとめ」（「あとから書き足した分」も）を消す。最初の会話の見出しか文字起こしの行の手前まで。
    /// まとめが無ければ何もしない。消したら true。
    func deleteDaySummary(day: String) async throws -> Bool {
        let docId = try await documentId(for: day)
        let paragraphs = try await paragraphs(docId: docId)
        guard let first = paragraphs.firstIndex(where: { $0.text.hasPrefix("1日のまとめ") }) else { return false }
        let stop = paragraphs.indices.dropFirst(first + 1).first { i in
            let text = paragraphs[i].text
            return Self.isTimeLine(text)
                || Self.conversationHeading.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) != nil
        } ?? paragraphs.count - 1
        guard stop > first else { return false }
        let range = paragraphs[first].start..<paragraphs[stop].start
        guard !range.isEmpty else { return false }
        _ = try await request("POST", "https://docs.googleapis.com/v1/documents/\(docId):batchUpdate",
                              json: ["requests": [["deleteContentRange": ["range": ["startIndex": range.lowerBound,
                                                                                     "endIndex": range.upperBound]]]]])
        return true
    }

    /// 行を1つ差し戻す。next の行があればその前に、無ければ previous の行のあとに、どちらも無ければ末尾に入れる。
    /// 差し込んだ位置と長さを返す。
    func insertLine(_ line: String, before next: String?, after previous: String?, day: String) async throws -> (at: Int, length: Int) {
        let docId = try await documentId(for: day)
        let paragraphs = try await paragraphs(docId: docId)
        let text: String
        let at: Int
        if let next, let p = paragraphs.first(where: { $0.text == next }) {
            at = p.start
            text = line + "\n"
        } else if let previous, let p = paragraphs.first(where: { $0.text == previous }) {
            at = p.end - 1
            text = "\n" + line
        } else {
            at = max(1, (paragraphs.last?.end ?? 2) - 1)
            text = line + "\n"
        }
        _ = try await request("POST", "https://docs.googleapis.com/v1/documents/\(docId):batchUpdate",
                              json: ["requests": [["insertText": ["location": ["index": at], "text": text]]]])
        return (at, text.utf16.count)
    }

    /// 中身が text と同じ段落があるか。
    func hasParagraph(_ text: String, day: String) async throws -> Bool {
        try await paragraphs(docId: documentId(for: day)).contains { $0.text == text }
    }

    /// anchor の行のすぐ前に、行を入れる（見つからなければ何もしない）。
    func insertLines(_ lines: [String], before anchor: String, day: String) async throws {
        let docId = try await documentId(for: day)
        guard !lines.isEmpty, let p = try await paragraphs(docId: docId).first(where: { $0.text == anchor }) else { return }
        let text = lines.joined(separator: "\n") + "\n"
        _ = try await request("POST", "https://docs.googleapis.com/v1/documents/\(docId):batchUpdate",
                              json: ["requests": [["insertText": ["location": ["index": p.start], "text": text]]]])
    }

    /// ドキュメントの中の文字を置き換える（見つかったところすべて）。
    func replaceAll(_ pairs: [(find: String, replace: String)], day: String) async throws {
        guard !pairs.isEmpty else { return }
        let docId = try await documentId(for: day)
        // 1回に送る量を抑えるため、100件ずつに分ける
        for start in stride(from: 0, to: pairs.count, by: 100) {
            let requests: [[String: Any]] = pairs[start..<min(pairs.count, start + 100)].map { pair in
                ["replaceAllText": ["containsText": ["text": pair.find, "matchCase": true], "replaceText": pair.replace]]
            }
            _ = try await request("POST", "https://docs.googleapis.com/v1/documents/\(docId):batchUpdate",
                                  json: ["requests": requests])
        }
    }

    /// このアプリが作ったファイルのうち、名前が prefix で始まるものをゴミ箱に入れる。
    func trashFiles(namedWithPrefix prefix: String) async throws {
        let quoted = prefix.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "'", with: "\\'")
        var comps = URLComponents(string: "https://www.googleapis.com/drive/v3/files")!
        comps.queryItems = [URLQueryItem(name: "q", value: "name contains '\(quoted)' and trashed = false"),
                            URLQueryItem(name: "fields", value: "files(id,name)")]
        let found = try await request("GET", comps.url!.absoluteString)
        for file in found["files"] as? [[String: Any]] ?? [] {
            guard let id = file["id"] as? String, (file["name"] as? String)?.hasPrefix(prefix) == true else { continue }
            _ = try await request("PATCH", "https://www.googleapis.com/drive/v3/files/\(id)", json: ["trashed": true])
        }
    }

    // MARK: - 音声

    /// 音声を「LifeLog/音声/日付」フォルダに上げて、ドライブ上の id を返す。
    func uploadAudio(_ url: URL, day: String) async throws -> String {
        let folder = try await audioFolder(day: day)
        // 数 MB あるので、途中で切れても安全な resumable で上げる
        var start = try await authorized("POST", "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id")
        start.setValue("application/json; charset=UTF-8", forHTTPHeaderField: "Content-Type")
        start.setValue("audio/mp4", forHTTPHeaderField: "X-Upload-Content-Type")
        start.httpBody = try JSONSerialization.data(withJSONObject: ["name": url.lastPathComponent, "parents": [folder]])
        let (_, opened) = try await send(start)
        guard let location = opened.value(forHTTPHeaderField: "Location"), let uploadURL = URL(string: location) else {
            throw GoogleError.unexpected("アップロードを始められませんでした")
        }
        var put = URLRequest(url: uploadURL)
        put.httpMethod = "PUT"
        put.setValue("audio/mp4", forHTTPHeaderField: "Content-Type")
        put.timeoutInterval = 300
        let uploaded = try await URLSession.shared.upload(for: put, fromFile: url)
        let (data, _) = try Self.checked(uploaded)
        guard let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let id = json["id"] as? String else { throw GoogleError.unexpected("アップロード結果に id がありません") }
        return id
    }

    /// ドライブに上げた音声を取ってくる。
    func downloadAudio(id: String) async throws -> Data {
        let req = try await authorized("GET", "https://www.googleapis.com/drive/v3/files/\(id)?alt=media")
        return try await send(req).0
    }

    private func audioFolder(day: String) async throws -> String {
        if let id = defaults.string(forKey: "audioFolder-\(day)") { return id }
        let root: String
        if let id = defaults.string(forKey: "audioFolder") {
            root = id
        } else {
            root = try await findOrCreate(name: "音声", mimeType: "application/vnd.google-apps.folder", parent: try await folderId())
            defaults.set(root, forKey: "audioFolder")
        }
        let id = try await findOrCreate(name: day, mimeType: "application/vnd.google-apps.folder", parent: root)
        defaults.set(id, forKey: "audioFolder-\(day)")
        return id
    }

    // MARK: - 端末間の同期

    /// 「LifeLog/同期」フォルダのファイル
    struct SyncFile {
        let id: String
        let name: String
        let modified: String
    }

    private func syncFolder() async throws -> String {
        if let id = defaults.string(forKey: "syncFolder") { return id }
        let id = try await findOrCreate(name: "同期", mimeType: "application/vnd.google-apps.folder", parent: try await folderId())
        defaults.set(id, forKey: "syncFolder")
        return id
    }

    func syncFiles() async throws -> [SyncFile] {
        let folder = try await syncFolder()
        var result: [SyncFile] = []
        var token: String?
        repeat {
            var comps = URLComponents(string: "https://www.googleapis.com/drive/v3/files")!
            var items = [URLQueryItem(name: "q", value: "'\(folder)' in parents and trashed = false"),
                         URLQueryItem(name: "fields", value: "nextPageToken,files(id,name,modifiedTime)"),
                         URLQueryItem(name: "pageSize", value: "1000")]
            if let token { items.append(URLQueryItem(name: "pageToken", value: token)) }
            comps.queryItems = items
            let page = try await request("GET", comps.url!.absoluteString)
            for file in page["files"] as? [[String: Any]] ?? [] {
                guard let id = file["id"] as? String, let name = file["name"] as? String else { continue }
                result.append(SyncFile(id: id, name: name, modified: file["modifiedTime"] as? String ?? ""))
            }
            token = page["nextPageToken"] as? String
        } while token != nil
        return result
    }

    /// 同期フォルダの、その名前のファイルの id（無ければ nil。s61 の外出の印）
    func syncFileID(named name: String) async throws -> String? {
        let folder = try await syncFolder()
        let escaped = name.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "'", with: "\\'")
        var comps = URLComponents(string: "https://www.googleapis.com/drive/v3/files")!
        comps.queryItems = [URLQueryItem(name: "q", value: "'\(folder)' in parents and name = '\(escaped)' and trashed = false"),
                            URLQueryItem(name: "fields", value: "files(id,modifiedTime)"),
                            URLQueryItem(name: "orderBy", value: "modifiedTime desc"),
                            URLQueryItem(name: "pageSize", value: "5")]
        let page = try await request("GET", comps.url!.absoluteString)
        return (page["files"] as? [[String: Any]])?.first?["id"] as? String
    }

    func downloadSync(id: String) async throws -> Data {
        let req = try await authorized("GET", "https://www.googleapis.com/drive/v3/files/\(id)?alt=media")
        return try await send(req).0
    }

    /// 同期のファイルを書く。id があれば中身を置き換え、無ければ（または消えていれば）作る。書いたファイルの id を返す。
    @discardableResult
    /// 2026-11-16（強化案 83）: 同じファイル（id）に、前に書いたのと同じ中身なら書かない。
    func uploadSync(_ data: Data, name: String, id: String?) async throws -> String? {
        let stampKey = "driveStamp-sync-" + name
        let stamp = DriveStamp.digest(data)
        if let id, defaults.string(forKey: stampKey) == id + "|" + stamp {
            Tally.add("drive.skipSame")
            return id
        }
        let written = try await uploadSyncNow(data, name: name, id: id)
        if let written { defaults.set(written + "|" + stamp, forKey: stampKey) }
        return written
    }

    private func uploadSyncNow(_ data: Data, name: String, id: String?) async throws -> String? {
        if let id {
            var req = try await authorized("PATCH", "https://www.googleapis.com/upload/drive/v3/files/\(id)?uploadType=media&fields=id")
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = data
            do {
                _ = try await send(req)
                return id
            } catch GoogleError.http(404, _) {
                // 消されていたら作り直す
            }
        }
        let boundary = "lifelog-\(UUID().uuidString)"
        var body = Data()
        let meta = try JSONSerialization.data(withJSONObject: ["name": name, "parents": [try await syncFolder()],
                                                               "mimeType": "application/json"])
        body.append("--\(boundary)\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".data(using: .utf8)!)
        body.append(meta)
        body.append("\r\n--\(boundary)\r\nContent-Type: application/json\r\n\r\n".data(using: .utf8)!)
        body.append(data)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)
        var req = try await authorized("POST", "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id")
        req.setValue("multipart/related; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        req.timeoutInterval = 120
        let (data, _) = try await send(req)
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["id"] as? String
    }

    // MARK: - Drive

    private func documentId(for day: String) async throws -> String {
        if let id = defaults.string(forKey: "doc-\(day)") { return id }
        // 人物ノートは「人物ノート」フォルダに作る（2026-11-09。LifeLog フォルダの中が増えすぎたため）
        let folder = day.hasPrefix(Self.personNotePrefix) ? try await subfolder(Self.personNoteFolder) : try await folderId()
        let id = try await findOrCreate(name: day, mimeType: "application/vnd.google-apps.document", parent: folder)
        defaults.set(id, forKey: "doc-\(day)")
        return id
    }

    // MARK: - 人物ノートのフォルダ（2026-11-09）

    static let personNotePrefix = "人物ノート - "
    static let personNoteFolder = "人物ノート"
    private static let notesMovedKey = "personNotesMoved"

    /// LifeLog フォルダの中のフォルダ（無ければ作る）
    private func subfolder(_ name: String) async throws -> String {
        let key = "subfolder-\(name)"
        if let id = defaults.string(forKey: key) { return id }
        let id = try await findOrCreate(name: name, mimeType: "application/vnd.google-apps.folder", parent: try await folderId())
        defaults.set(id, forKey: key)
        return id
    }

    /// LifeLog フォルダの直下にある「人物ノート - 名前」を、「人物ノート」フォルダに移す（消さない。1回だけ。中身と id はそのまま）
    func movePersonNotesIfNeeded() async {
        guard !defaults.bool(forKey: Self.notesMovedKey) else { return }
        do {
            let root = try await folderId()
            let target = try await subfolder(Self.personNoteFolder)
            var comps = URLComponents(string: "https://www.googleapis.com/drive/v3/files")!
            comps.queryItems = [URLQueryItem(name: "q", value: "'\(root)' in parents and trashed = false"
                                             + " and mimeType = 'application/vnd.google-apps.document'"),
                                URLQueryItem(name: "fields", value: "files(id,name)"),
                                URLQueryItem(name: "pageSize", value: "1000")]
            let page = try await request("GET", comps.url!.absoluteString)
            for file in page["files"] as? [[String: Any]] ?? [] {
                guard let id = file["id"] as? String, (file["name"] as? String)?.hasPrefix(Self.personNotePrefix) == true else { continue }
                _ = try await request("PATCH", "https://www.googleapis.com/drive/v3/files/\(id)?addParents=\(target)&removeParents=\(root)",
                                      json: [:])
            }
            defaults.set(true, forKey: Self.notesMovedKey)
        } catch {
            // 次の機会にもう一度（移したものは、もう直下に無いので二度は動かない）
        }
    }

    // MARK: - 控え

    private func backupFolder() async throws -> String {
        if let id = defaults.string(forKey: "backupFolder") { return id }
        let id = try await findOrCreate(name: "控え", mimeType: "application/vnd.google-apps.folder", parent: try await folderId())
        defaults.set(id, forKey: "backupFolder")
        return id
    }

    /// 「控え」フォルダに控えを1つ書き、名前が prefix で始まる古い控えは新しい keep 個を残してゴミ箱に入れる。
    func uploadBackup(_ data: Data, name: String, prefix: String, keep: Int) async throws {
        var folder = try await backupFolder()
        do {
            try await uploadFile(data, name: name, parent: folder)
        } catch GoogleError.http(404, _) {
            // フォルダが消されていたら作り直す
            defaults.removeObject(forKey: "backupFolder")
            folder = try await backupFolder()
            try await uploadFile(data, name: name, parent: folder)
        }
        var comps = URLComponents(string: "https://www.googleapis.com/drive/v3/files")!
        comps.queryItems = [URLQueryItem(name: "q", value: "'\(folder)' in parents and trashed = false"),
                            URLQueryItem(name: "fields", value: "files(id,name)"),
                            URLQueryItem(name: "pageSize", value: "1000")]
        let page = try await request("GET", comps.url!.absoluteString)
        let mine = (page["files"] as? [[String: Any]] ?? []).compactMap { file -> (id: String, name: String)? in
            guard let id = file["id"] as? String, let name = file["name"] as? String, name.hasPrefix(prefix) else { return nil }
            return (id, name)
        }.sorted { $0.name > $1.name }
        for old in mine.dropFirst(keep) {
            _ = try? await request("PATCH", "https://www.googleapis.com/drive/v3/files/\(old.id)", json: ["trashed": true])
        }
    }

    /// LifeLog フォルダの中のフォルダ（folder）に、JSON のファイルを1つ置く。同じ名前がもうあれば何もしない。2026-11-08
    func uploadIfMissing(_ data: Data, name: String, folder: String) async throws {
        let key = "subfolder-\(folder)"
        func parent() async throws -> String {
            if let id = defaults.string(forKey: key) { return id }
            let id = try await findOrCreate(name: folder, mimeType: "application/vnd.google-apps.folder", parent: try await folderId())
            defaults.set(id, forKey: key)
            return id
        }
        var id = try await parent()
        func exists(_ parent: String) async throws -> Bool {
            let quoted = name.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "'", with: "\\'")
            var comps = URLComponents(string: "https://www.googleapis.com/drive/v3/files")!
            comps.queryItems = [URLQueryItem(name: "q", value: "name = '\(quoted)' and '\(parent)' in parents and trashed = false"),
                                URLQueryItem(name: "fields", value: "files(id)")]
            let found = try await request("GET", comps.url!.absoluteString)
            return !((found["files"] as? [[String: Any]]) ?? []).isEmpty
        }
        do {
            if try await exists(id) { return }
            try await uploadFile(data, name: name, parent: id)
        } catch GoogleError.http(404, _) {
            // フォルダが消されていたら作り直す
            defaults.removeObject(forKey: key)
            id = try await parent()
            try await uploadFile(data, name: name, parent: id)
        }
    }

    /// ドライブの使っている量と上限（バイト。上限が無い契約なら nil）。2026-11-06
    func storageQuota() async throws -> (used: Int64, limit: Int64?) {
        let about = try await request("GET", "https://www.googleapis.com/drive/v3/about?fields=storageQuota")
        let quota = about["storageQuota"] as? [String: Any] ?? [:]
        func number(_ key: String) -> Int64? {
            if let s = quota[key] as? String { return Int64(s) }
            return (quota[key] as? NSNumber)?.int64Value
        }
        return (number("usage") ?? 0, number("limit"))
    }

    /// 「控え」フォルダのファイル（ほかの端末の分も）
    func backupFiles() async throws -> [SyncFile] {
        let folder = try await backupFolder()
        var comps = URLComponents(string: "https://www.googleapis.com/drive/v3/files")!
        comps.queryItems = [URLQueryItem(name: "q", value: "'\(folder)' in parents and trashed = false"),
                            URLQueryItem(name: "fields", value: "files(id,name,modifiedTime)"),
                            URLQueryItem(name: "pageSize", value: "1000")]
        let page = try await request("GET", comps.url!.absoluteString)
        return (page["files"] as? [[String: Any]] ?? []).compactMap { file in
            guard let id = file["id"] as? String, let name = file["name"] as? String else { return nil }
            return SyncFile(id: id, name: name, modified: file["modifiedTime"] as? String ?? "")
        }
    }

    private func uploadFile(_ data: Data, name: String, parent: String) async throws {
        let boundary = "lifelog-\(UUID().uuidString)"
        var body = Data()
        let meta = try JSONSerialization.data(withJSONObject: ["name": name, "parents": [parent], "mimeType": "application/json"])
        body.append("--\(boundary)\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".data(using: .utf8)!)
        body.append(meta)
        body.append("\r\n--\(boundary)\r\nContent-Type: application/json\r\n\r\n".data(using: .utf8)!)
        body.append(data)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)
        var req = try await authorized("POST", "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id")
        req.setValue("multipart/related; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        req.timeoutInterval = 120
        _ = try await send(req)
    }

    private func folderId() async throws -> String {
        if let id = defaults.string(forKey: "folderId") { return id }
        let id = try await findOrCreate(name: Self.folderName, mimeType: "application/vnd.google-apps.folder", parent: nil)
        defaults.set(id, forKey: "folderId")
        return id
    }

    private func findOrCreate(name: String, mimeType: String, parent: String?) async throws -> String {
        let quoted = name.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "'", with: "\\'")
        var q = "name = '\(quoted)' and mimeType = '\(mimeType)' and trashed = false"
        if let parent { q += " and '\(parent)' in parents" }
        var comps = URLComponents(string: "https://www.googleapis.com/drive/v3/files")!
        comps.queryItems = [URLQueryItem(name: "q", value: q), URLQueryItem(name: "fields", value: "files(id)")]
        let found = try await request("GET", comps.url!.absoluteString)
        if let files = found["files"] as? [[String: Any]], let id = files.first?["id"] as? String {
            return id
        }
        var meta: [String: Any] = ["name": name, "mimeType": mimeType]
        if let parent { meta["parents"] = [parent] }
        let created = try await request("POST", "https://www.googleapis.com/drive/v3/files?fields=id", json: meta)
        guard let id = created["id"] as? String else { throw GoogleError.unexpected("作成結果に id がありません") }
        return id
    }

    // MARK: - HTTP

    private func request(_ method: String, _ url: String, json: [String: Any]? = nil) async throws -> [String: Any] {
        var req = try await authorized(method, url)
        if let json {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: json)
        }
        let (data, _) = try await send(req)
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
    }

    private func authorized(_ method: String, _ url: String) async throws -> URLRequest {
        guard let user = GIDSignIn.sharedInstance.currentUser else { throw GoogleError.notSignedIn }
        let fresh = try await user.refreshTokensIfNeeded()
        var req = URLRequest(url: URL(string: url)!)
        req.httpMethod = method
        req.setValue("Bearer \(fresh.accessToken.tokenString)", forHTTPHeaderField: "Authorization")
        return req
    }

    private func send(_ req: URLRequest) async throws -> (Data, HTTPURLResponse) {
        // 429 を受けたあとは、止めている時間が過ぎるまで書き込みを送らない（読むのは送る。2026-11-16。強化案 83）
        let isWrite = (req.httpMethod ?? "GET") != "GET"
        if isWrite, Self.backoff.blocked(at: .now), let until = Self.backoff.until {
            Tally.add("drive.blocked")
            throw GoogleError.backoff(until: until)
        }
        let result = try await URLSession.shared.data(for: req)
        if let http = result.1 as? HTTPURLResponse {
            if DriveRetry.isRateLimited(http.statusCode, String(data: result.0, encoding: .utf8) ?? "") {
                Tally.add("drive.429")
                Self.backoff.rateLimited(retryAfter: DriveRetry.retryAfter(http.value(forHTTPHeaderField: "Retry-After"), now: .now),
                                         at: .now)
                Self.saveBackoff()
            } else if isWrite, (200..<300).contains(http.statusCode), Self.backoff.strikes > 0 {
                Self.backoff.succeeded()
                Self.saveBackoff()
            }
        }
        return try Self.checked(result)
    }

    // MARK: - 429 のあとの止め（2026-11-16。強化案 83。DriveWrites.swift）

    private static let backoffKey = "driveBackoff"
    private static var backoff: DriveBackoff = {
        guard let data = UserDefaults.standard.data(forKey: backoffKey),
              let value = try? JSONDecoder().decode(DriveBackoff.self, from: data) else { return DriveBackoff() }
        return value
    }()

    private static func saveBackoff() {
        if let data = try? JSONEncoder().encode(backoff) { UserDefaults.standard.set(data, forKey: backoffKey) }
    }

    /// 書き込みを止めている残りの秒（止めていなければ 0）
    static var backoffRemaining: TimeInterval { backoff.remaining(at: .now) }

    private static func checked(_ result: (Data, URLResponse)) throws -> (Data, HTTPURLResponse) {
        let (data, response) = result
        guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            throw GoogleError.http(status, String(data: data, encoding: .utf8) ?? "")
        }
        return (data, http)
    }
}

enum GoogleError: LocalizedError {
    case notSignedIn
    case http(Int, String)
    case unexpected(String)
    /// 429 を受けたので、until まで書き込みを止めている（送っていない）
    case backoff(until: Date)

    var errorDescription: String? {
        switch self {
        case .notSignedIn: "Google にログインしていません"
        case .http(let code, let body): "Google API エラー \(code): \(body.prefix(200))"
        case .unexpected(let message): message
        case .backoff(let until): "ドライブの書き込みが多すぎたので、\(Int(max(0, until.timeIntervalSinceNow))) 秒休んでいます"
        }
    }
}
