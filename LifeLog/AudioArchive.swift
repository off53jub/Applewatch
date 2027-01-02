import Foundation
import Network

/// 文字起こしが終わった音声を、Wi-Fi のときにドライブの「LifeLog/音声/日付」に上げる。
/// 手元の音声は26時間たったら消すが、まだ上げていない分は上げ終わるまで残す。
/// 手元に無い音声も、上げてあればドライブから取ってきて聞ける。
@MainActor
final class AudioArchive {
    /// ドライブに保存するか
    var enabled: () -> Bool = { false }
    private let docs: GoogleDocs
    private let monitor = NWPathMonitor()
    private var onWiFi = false
    private var online = false
    /// Wi-Fi につながっているか（モバイル通信・テザリングでは false）
    var isOnWiFi: Bool { onWiFi }
    /// ネットにつながっているか（Wi-Fi でもモバイル通信でも。家の PC の外からの見張り。2026-11-15。PCSilence.swift）
    var isOnline: Bool { online }
    /// ファイル名 → ドライブ上の id
    private var uploaded: [String: String]
    /// ほかの端末が上げた音声（ファイル名 → ドライブ上の id）。端末間の同期で受け取る
    private var remote: [String: String]

    private static let storeURL = URL.applicationSupportDirectory.appendingPathComponent("uploads.json")
    private static let remoteURL = URL.applicationSupportDirectory.appendingPathComponent("uploads-remote.json")
    private static let cacheDir: URL = {
        let dir = URL.cachesDirectory.appendingPathComponent("audio", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }()

    private let dayFormatter: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()

    // 2027-01-02（s88）: 少し上げるたびに、今まで上げた全部の一覧（1 日 900 本ずつ増える）を書き直していた。
    // 上げた 1 本ごとに後ろの控えへ 1 行だけ書き、500 本で本体に入れる（1 本ごとに残るので、落ちても上げ直さない）
    struct Uploaded: Codable, Equatable {
        let name: String
        let id: String
    }

    static let tailName = "uploads-add.jsonl"
    private static let tail = S88Tail<Uploaded>(url: URL.applicationSupportDirectory.appendingPathComponent(tailName), limit: 500)
    private var tailCount = 0
    /// 控えにも本体にも書けなかった分がある（容量が足りないなど）。本体を書き直せるまで、控えには足さない
    private var unwritten = false

    init(docs: GoogleDocs) {
        self.docs = docs
        uploaded = (try? JSONDecoder().decode([String: String].self, from: Data(contentsOf: Self.storeURL))) ?? [:]
        let added = Self.tail.rows()
        tailCount = added.count
        for row in added { uploaded[row.name] = row.id }
        remote = (try? JSONDecoder().decode([String: String].self, from: Data(contentsOf: Self.remoteURL))) ?? [:]
        monitor.pathUpdateHandler = { [weak self] path in
            // モバイル通信やテザリングでは上げない
            let wifi = path.status == .satisfied && !path.isExpensive && !path.isConstrained
            let reachable = path.status == .satisfied
            Task { @MainActor in
                self?.onWiFi = wifi
                self?.online = reachable
            }
        }
        monitor.start(queue: DispatchQueue(label: "LifeLog.network"))
    }

    var pendingCount: Int {
        Storage.keptAudio().filter { uploaded[$0.lastPathComponent] == nil }.count
    }

    /// Wi-Fi なら、まだ上げていない音声を古い順に上げる。そのあと古い手元の音声を片付ける。
    func uploadPending() async {
        if enabled(), onWiFi {
            for file in Storage.keptAudio() where uploaded[file.lastPathComponent] == nil {
                if Task.isCancelled || !onWiFi { break }
                let day = dayFormatter.string(from: Storage.startDate(of: file) ?? .now)
                do {
                    let id = try await docs.uploadAudio(file, day: day)
                    uploaded[file.lastPathComponent] = id
                    note(Uploaded(name: file.lastPathComponent, id: id))
                } catch {
                    // 通信が切れたなどは、次の機会にやり直す
                    break
                }
            }
        }
        prune()
    }

    /// 聞ける場所。手元に無ければドライブから取ってくる（一度取ったものはしばらく取っておく）。
    func playableURL(for name: String) async -> URL? {
        if let local = Storage.keptAudio(named: name) { return local }
        let cached = Self.cacheDir.appendingPathComponent(name)
        if FileManager.default.fileExists(atPath: cached.path) { return cached }
        guard let id = uploaded[name] ?? remote[name], let data = try? await docs.downloadAudio(id: id) else { return nil }
        try? data.write(to: cached, options: .atomic)
        return cached
    }

    func canPlay(_ name: String) -> Bool {
        uploaded[name] != nil || remote[name] != nil || Storage.keptAudio(named: name) != nil
    }

    // MARK: - 端末間の同期

    /// この端末が上げた音声の一覧（ほかの端末が聞き直しに使う）
    func syncCopy() -> [String: String] { uploaded }

    /// s61: ほかの端末（家の iPad）が上げた音声か（この端末が上げた音声と同じ名前なら false）
    func isPeerAudio(_ name: String) -> Bool { remote[name] != nil && uploaded[name] == nil }

    /// s61: この端末の音声か（上げたもの・まだ手元にあるもの）
    func isOwnAudio(_ name: String) -> Bool { uploaded[name] != nil || Storage.keptAudio(named: name) != nil }

    /// ほかの端末が上げた音声の一覧を受け取る。
    func mergeRemote(_ list: [String: String]) {
        let next = remote.merging(list) { _, new in new }
        guard next != remote else { return }
        remote = next
        if let data = try? JSONEncoder().encode(remote) {
            try? data.write(to: Self.remoteURL, options: .atomic)
        }
    }

    private func prune() {
        let old = Date.now.addingTimeInterval(-Storage.keepAudioFor)
        for file in Storage.keptAudio() where (Storage.startDate(of: file) ?? .distantPast) < old {
            // 保存する設定なのに、まだ上げていない分は残す
            if enabled(), uploaded[file.lastPathComponent] == nil { continue }
            try? FileManager.default.removeItem(at: file)
        }
    }

    /// 上げた 1 本を残す。本体が無い・控えが長くなった・控えに書けないときは、本体を書き直す
    private func note(_ row: Uploaded) {
        if !unwritten, tailCount < Self.tail.limit, FileManager.default.fileExists(atPath: Self.storeURL.path), Self.tail.append([row]) {
            tailCount += 1
            return
        }
        guard let data = try? JSONEncoder().encode(uploaded),
              (try? data.write(to: Self.storeURL, options: .atomic)) != nil else {
            unwritten = true
            return
        }
        unwritten = false
        WriteMeter.note("uploads", data.count)
        Self.tail.clear()
        tailCount = 0
    }
}
