import CoreLocation
import Observation
import Photos
import SwiftUI
import UIKit

// s87（2026-12-31）: 「記録」と「日記」の材料を集める。決まりは S87Rules.swift。
// - S87Book: 家の PC の GET /daypage（features の "daypage"）の写し。日ごとに端末に置く（同期しない）ので、つながらなくても前に見た日は出る
// - S87DayModel: 1 日の材料（過ごし方・会話・写真・道・歩数・睡眠）。写真と位置は端末の中だけで使い、どこにも送らない
// 中身の文は記録（ログ）に書かない。

@MainActor
@Observable
final class S87Book {
    static let shared = S87Book()

    nonisolated static let folder = "daypage"
    nonisolated static let feature = "daypage"
    private nonisolated static let indexFile = "index"

    private(set) var pages: [String: S87Page] = [:]
    /// 日 → 見出し
    private(set) var heads: [String: String] = [:]
    /// 「今日」から「記録」のこの日を開く（記録の画面が受け取ったら nil に戻す）
    var wanted: String?
    @ObservationIgnored private var tried: [String: Date] = [:]
    @ObservationIgnored private var indexRead = false

    private init() {}

    nonisolated static var directory: URL {
        URL.applicationSupportDirectory.appendingPathComponent(folder, isDirectory: true)
    }

    private static func url(_ name: String) -> URL { directory.appendingPathComponent(name + ".json") }

    private static func read<T: Decodable>(_ type: T.Type, _ name: String) -> T? {
        guard let data = try? Data(contentsOf: url(name)) else { return nil }
        return try? JSONDecoder().decode(type, from: data)
    }

    nonisolated static func write<T: Encodable>(_ value: T, _ name: String) {
        guard let data = try? JSONEncoder().encode(value) else { return }
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try? data.write(to: directory.appendingPathComponent(name + ".json"), options: .atomic)
    }

    /// 端末の写しを読む（まだ読んでいないとき）
    func loadSaved(_ day: String) {
        if pages[day] == nil, let saved = Self.read(S87Page.self, day), saved.day == day { pages[day] = saved }
        if !indexRead {
            indexRead = true
            heads = Self.read([String: String].self, Self.indexFile) ?? [:]
        }
    }

    /// 家の PC から読み直す（間は S87PageRules.again）。つながらない・まだ配らない版なら、写しのまま
    func refresh(_ day: String, pc: HomePC, force: Bool = false, now: Date = .now) async {
        loadSaved(day)
        guard pc.isConfigured, pc.shouldTry, pc.features.contains(Self.feature) else { return }
        let last = max(tried[day] ?? .distantPast, pages[day]?.fetched ?? .distantPast)
        if !force, now.timeIntervalSince(last) < S87PageRules.again(day: day, now: now) { return }
        tried[day] = now
        guard let data = try? await pc.getJSONData("daypage", query: [URLQueryItem(name: "day", value: day)], timeout: 10),
              var page = S87PageRules.decode(data, day: day) else { return }
        page.fetched = now
        pages[day] = page
        if let head = page.headline { heads[day] = head }
        Self.write(page, day)
        Tally.add("s87.page.fetched")
    }

    /// 日 → 見出しの一覧（6 時間に 1 回まで）
    func refreshHeads(pc: HomePC, now: Date = .now) async {
        guard pc.isConfigured, pc.shouldTry, pc.features.contains(Self.feature),
              now.timeIntervalSince(tried[Self.indexFile] ?? .distantPast) > 6 * 3600 else { return }
        tried[Self.indexFile] = now
        guard let data = try? await pc.getJSONData("daypage/index", timeout: 15), let found = S87PageRules.decodeIndex(data) else { return }
        heads.merge(found) { _, new in new }
        Self.write(heads, Self.indexFile)
    }
}

/// 並べる写真 1 枚
struct S87Photo: Identifiable {
    let id: String
    let taken: Date
    let favorite: Bool
    let image: UIImage
    /// 大きく見るときの元（見本の絵は nil）
    let asset: PHAsset?
}

@MainActor
@Observable
final class S87DayModel {
    private(set) var day = ""
    private(set) var activities: [Activity] = []
    private(set) var newer: [ConversationLog.Conversation] = []
    private(set) var talks: [ConversationLog.Conversation] = []
    /// 大きく出してよい写真（職場の時間を除いたもの）
    private(set) var photos: [S87Photo] = []
    private(set) var cover: UIImage?
    private(set) var coverID: String?
    /// 一覧の行に出す枚数を数えるための、その日の写真の時刻（全部）
    private(set) var taken: [Date] = []
    private(set) var building = false
    private(set) var loaded = false
    private(set) var spots: [S87Route.Spot] = []
    private(set) var fineRoute = false
    private(set) var steps: Int?
    private(set) var sleepMin: Int?
    private(set) var distanceKm: Double?
    /// 前に読んだ写真の並び（同じなら読み直さない）
    @ObservationIgnored private var asked: [String]?

    /// 画面に並べる写真の数の上限（多い日は、間をあけて選ぶ）
    static let photoLimit = 24

    var page: S87Page? { S87Book.shared.pages[day] }
    var talkMinutes: Int { S87Text.talkMinutes(talks.filter { $0.media == nil }.map { (start: $0.start, end: $0.end) }) }

    var isEmpty: Bool { activities.isEmpty && newer.isEmpty && photos.isEmpty && page == nil }

    /// 大きく見るときの並び
    var pagerPhotos: [DayPhoto] {
        photos.compactMap { p in p.asset.map { DayPhoto(id: p.id, asset: $0, taken: p.taken, thumbnail: p.image) } }
    }

    func photoCount(from: Date, to: Date) -> Int { taken.filter { $0 >= from && $0 <= to }.count }

    /// 1 日を集める。すぐ出せるもの → 家の PC・写真・歩数 → 過ごし方の作り直し の順
    func load(_ day: String, pipeline: Pipeline, scale: CGFloat, force: Bool = false) async {
        if self.day != day { reset(day) }
        let book = S87Book.shared
        book.loadSaved(day)
        readSaved(pipeline)
        applyPage(pipeline)
        // 日付を続けて送っているあいだは、重い仕事を始めない
        if !force { try? await Task.sleep(for: .milliseconds(250)) }
        guard current(day) else { return }
        await loadPhotos(pipeline, scale: scale)
        await book.refresh(day, pc: pipeline.homePC, force: force)
        guard current(day) else { return }
        applyPage(pipeline)
        await loadPhotos(pipeline, scale: scale)
        await loadHealth(pipeline)
        guard current(day) else { return }
        building = activities.isEmpty
        let made = await pipeline.activities(on: day, rebuild: force)
        guard current(day) else { return }
        activities = made
        building = false
        loaded = true
        updateNewer()
    }

    private func current(_ day: String) -> Bool { !Task.isCancelled && self.day == day }

    private func reset(_ day: String) {
        self.day = day
        activities = []
        newer = []
        talks = []
        photos = []
        cover = nil
        coverID = nil
        taken = []
        building = false
        loaded = false
        spots = []
        fineRoute = false
        steps = nil
        sleepMin = nil
        distanceKm = nil
        asked = nil
    }

    private func readSaved(_ pipeline: Pipeline) {
        talks = pipeline.conversations(on: day)
        if activities.isEmpty { activities = pipeline.savedActivities(on: day) }
        updateNewer()
    }

    private func updateNewer() {
        let last = activities.compactMap(\.last).max()
        newer = talks.filter { c in !c.lines.isEmpty && (last.map { c.start > $0 } ?? true) }
    }

    /// 家の PC のページと、端末に残っている位置（7 日分）から、道と数を決める
    private func applyPage(_ pipeline: Pipeline) {
        guard let from = S87Days.date(day) else { return }
        let to = Calendar.current.date(byAdding: .day, value: 1, to: from) ?? from.addingTimeInterval(86400)
        let points = pipeline.places.points(from: from, to: to)
        let route = S87Route.line(points: points, stays: page?.stays ?? [])
        spots = route.spots
        fineRoute = route.fine
        distanceKm = page?.distanceKm
        if steps == nil { steps = page?.steps }
        if sleepMin == nil { sleepMin = page?.sleepMin }
    }

    /// 今日と、家の PC から数が来ていない日は、端末のヘルスケアから
    private func loadHealth(_ pipeline: Pipeline) async {
        let day = self.day
        guard let start = S87Days.date(day) else { return }
        let today = Calendar.current.isDateInToday(start)
        guard today || steps == nil || sleepMin == nil else { return }
        guard let found = await pipeline.health.exportDay(start, key: day), current(day) else { return }
        if let n = found.steps, today || steps == nil { steps = n }
        if let s = found.sleep, today || sleepMin == nil { sleepMin = Int(s.asleep / 60) }
    }

    // MARK: 写真

    private func loadPhotos(_ pipeline: Pipeline, scale: CGFloat) async {
        let day = self.day
        guard let start = S87Days.date(day) else { return }
        let windows = S87Cover.workWindows(page, day: day, dayOff: DayOffCache.isOff(pipeline, start))
        #if DEBUG && targetEnvironment(simulator)
        if DemoData.isOn {
            show(S87Demo.photos(day: day).filter { S87Cover.allowed($0.taken, windows: windows) })
            taken = photos.map(\.taken)
            return
        }
        #endif
        guard DayPhotos.isShown else { return }
        let end = Calendar.current.date(byAdding: .day, value: 1, to: start) ?? start.addingTimeInterval(86400)
        let all = DayPhotos.assets(in: start...end.addingTimeInterval(-1), limit: 400)
        taken = all.compactMap(\.creationDate)
        let usable = Self.thinned(all.filter { a in a.creationDate.map { S87Cover.allowed($0, windows: windows) } ?? false }, to: Self.photoLimit)
        // 前と同じ並びなら読み直さない
        let ids = usable.map(\.localIdentifier)
        if ids == asked { return }
        let side = 360 * max(1, min(scale, 2))
        var found: [S87Photo] = []
        for asset in usable {
            guard current(day) else { return }
            guard let image = await DayPhotos.image(asset, size: CGSize(width: side, height: side), network: false),
                  let at = asset.creationDate else { continue }
            found.append(S87Photo(id: asset.localIdentifier, taken: at, favorite: asset.isFavorite, image: image, asset: asset))
        }
        guard current(day) else { return }
        asked = ids
        show(found)
        // 表紙だけ、大きい絵に取り替える
        guard let id = coverID, let asset = found.first(where: { $0.id == id })?.asset,
              let large = await DayPhotos.image(asset, size: CGSize(width: 1400, height: 1400), network: true),
              current(day), coverID == id else { return }
        cover = large
    }

    private func show(_ found: [S87Photo]) {
        photos = found
        let picked = S87Cover.pick(found.map { (taken: $0.taken, favorite: $0.favorite) }).map { found[$0] }
        coverID = picked?.id
        cover = picked?.image
    }

    /// 多いときは、間をあけて選ぶ（お気に入りは残す）
    static func thinned(_ assets: [PHAsset], to limit: Int) -> [PHAsset] {
        guard assets.count > limit else { return assets }
        let step = Double(assets.count) / Double(limit)
        var keep = Set((0..<limit).map { Int(Double($0) * step) })
        for (i, a) in assets.enumerated() where a.isFavorite { keep.insert(i) }
        return keep.sorted().prefix(limit + 6).map { assets[$0] }
    }
}

#if DEBUG && targetEnvironment(simulator)
/// 画面の自動撮影の見本（作り物の絵と文。座標は札幌の大通公園のまわり＝本人と関係のない、だれでも知っている所）
enum S87Demo {
    static func photos(day: String) -> [S87Photo] {
        let shots: [(clock: String, top: UIColor, bottom: UIColor)] = [
            ("12:20", .systemOrange, .systemPink), ("12:32", .systemTeal, .systemBlue),
            ("15:05", .systemGreen, .systemMint), ("19:40", .systemIndigo, .systemPurple),
        ]
        return shots.compactMap { s in
            guard let at = S87Days.time(s.clock, on: day) else { return nil }
            return S87Photo(id: day + s.clock, taken: at, favorite: false, image: picture(s.top, s.bottom), asset: nil)
        }
    }

    private static func picture(_ top: UIColor, _ bottom: UIColor) -> UIImage {
        let size = CGSize(width: 600, height: 600)
        return UIGraphicsImageRenderer(size: size).image { context in
            top.setFill()
            context.fill(CGRect(origin: .zero, size: size))
            bottom.setFill()
            context.cgContext.fillEllipse(in: CGRect(x: 120, y: 260, width: 520, height: 520))
        }
    }

    static func install(today: String, yesterday: String) {
        let stays: [S87Page.Stay] = [
            S87Page.Stay(start: "08:00", end: "10:00", lat: 43.0686, lon: 141.3508, name: "自宅", kind: "home"),
            S87Page.Stay(start: "10:30", end: "12:00", lat: 43.0606, lon: 141.3469, name: "見本の公園"),
            S87Page.Stay(start: "12:10", end: "13:30", lat: 43.0554, lon: 141.3530, name: "見本の餃子屋"),
            S87Page.Stay(start: "15:00", end: "16:00", lat: 43.0625, lon: 141.3636, name: "見本の美術館"),
            S87Page.Stay(start: "17:00", end: "23:00", lat: 43.0686, lon: 141.3508, name: "自宅", kind: "home"),
        ]
        for (day, head) in [(yesterday, "見本の公園と餃子の日"), (today, "見本の打ち合わせの日")] {
            var page = S87Page(day: day)
            page.headline = head
            page.weather = "晴れ・最高 12℃・最低 4℃"
            page.summary = "午前は見本の公園を歩き、昼は見本の餃子屋で友人と食べた。午後は美術館へ寄ってから帰った。"
            page.events = [
                S87Page.Event(time: "10:30", end: "12:00", text: "見本の公園を一周した。池のそばで写真を撮った。"),
                S87Page.Event(time: "12:10", end: "13:30", text: "見本の餃子屋で昼を食べた。焼き餃子を 2 皿たのんで、次の旅行の話をした。"),
                S87Page.Event(time: "15:00", end: "16:00", text: "見本の美術館で、夏の展示を見た。"),
                S87Page.Event(time: "19:30", text: "家で夕食を作った。"),
            ]
            page.stays = stays
            page.distanceKm = 4.6
            page.steps = 9240
            page.sleepMin = 412
            page.fetched = .now
            S87Book.write(page, day)
        }
        S87Book.write([today: "見本の打ち合わせの日", yesterday: "見本の公園と餃子の日"], "index")
    }
}
#endif
