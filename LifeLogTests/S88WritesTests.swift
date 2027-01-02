import AVFoundation
import XCTest
@testable import LifeLog

/// s88 の書き込みを減らす直し（S88Writes.swift）。音も文も作りもの。
final class S88WritesTests: XCTestCase {
    private var dir = URL.temporaryDirectory

    override func setUpWithError() throws {
        dir = URL.temporaryDirectory.appendingPathComponent("s88-" + UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws { try FileManager.default.removeItem(at: dir) }

    // MARK: 音

    /// 高さの変わる音に、決まった並びの雑音を混ぜたもの
    private func tone(_ name: String, rate: Double, channels: AVAudioChannelCount, seconds: Double,
                      settings: [String: Any]) throws -> URL {
        let url = dir.appendingPathComponent(name)
        let file = try AVAudioFile(forWriting: url, settings: settings)
        let format = file.processingFormat
        let frames = AVAudioFrameCount(rate * seconds)
        let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frames))
        buffer.frameLength = frames
        let data = try XCTUnwrap(buffer.floatChannelData)
        var seed: UInt32 = 7
        for i in 0..<Int(frames) {
            seed = seed &* 1_664_525 &+ 1_013_904_223
            let t = Double(i) / rate
            let v = 0.4 * sin(2 * .pi * (180 + 90 * t) * t) + 0.05 * (Double(seed >> 16) / 32768 - 1)
            for c in 0..<Int(channels) { data[c][i] = Float(c == 0 ? v : v * 0.5) }
        }
        try file.write(from: buffer)
        return url
    }

    private func assertSame(_ url: URL, file: StaticString = #filePath, line: UInt = #line) throws {
        let mine = try XCTUnwrap(S88Samples.load(url), file: file, line: line)
        let library = try S88Samples.fromLibrary(url)
        XCTAssertGreaterThan(mine.count, 16_000, file: file, line: line)
        XCTAssertEqual(mine.count, library.count, file: file, line: line)
        XCTAssertTrue(mine == library, "音の数字が部品の物と違う", file: file, line: line)
    }

    func testSamplesAreExactlyWhatTheLibraryWrites() throws {
        let pcm: (Double, Int) -> [String: Any] = { rate, channels in
            [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: rate, AVNumberOfChannelsKey: channels,
             AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false]
        }
        try assertSame(tone("same.wav", rate: 16_000, channels: 1, seconds: 3.3, settings: pcm(16_000, 1)))
        try assertSame(tone("down.wav", rate: 48_000, channels: 2, seconds: 2.7, settings: pcm(48_000, 2)))
        try assertSame(tone("odd.wav", rate: 44_100, channels: 1, seconds: 2.1, settings: pcm(44_100, 1)))
        // ふだんの区切りと同じ AAC（16kHz・1 チャンネル）
        try assertSame(tone("aac.m4a", rate: 16_000, channels: 1, seconds: 5, settings: [
            AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 16_000, AVNumberOfChannelsKey: 1, AVEncoderBitRateKey: 32_000,
        ]))
    }

    func testTooLongOrBrokenAudioIsLeftToTheLibrary() throws {
        let url = try tone("long.wav", rate: 16_000, channels: 1, seconds: 2, settings: [
            AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 16_000, AVNumberOfChannelsKey: 1, AVLinearPCMBitDepthKey: 16,
        ])
        XCTAssertNil(S88Samples.load(url, longest: 1.5))
        XCTAssertNotNil(S88Samples.load(url, longest: 2.5))
        let broken = dir.appendingPathComponent("broken.m4a")
        try Data("音ではない".utf8).write(to: broken)
        XCTAssertNil(S88Samples.load(broken))
    }

    // MARK: 足した分だけを書く

    private struct Row: Codable, Equatable {
        let name: String
        let n: Int
    }

    func testTailAddsReadsAndClears() throws {
        let tail = S88Tail<Row>(url: dir.appendingPathComponent("add.jsonl"), limit: 3)
        XCTAssertEqual(tail.rows(), [])
        XCTAssertTrue(tail.append([Row(name: "一", n: 1)]))
        XCTAssertTrue(tail.append([Row(name: "二\n行", n: 2), Row(name: "三", n: 3)]))
        XCTAssertTrue(tail.append([]))
        XCTAssertEqual(tail.rows().map(\.n), [1, 2, 3])
        XCTAssertEqual(tail.rows()[1].name, "二\n行")
        tail.clear()
        XCTAssertEqual(tail.rows(), [])
    }

    func testTailSurvivesAHalfWrittenLine() throws {
        let url = dir.appendingPathComponent("add.jsonl")
        let tail = S88Tail<Row>(url: url, limit: 3)
        XCTAssertTrue(tail.append([Row(name: "一", n: 1)]))
        let handle = try FileHandle(forWritingTo: url)
        try handle.seekToEnd()
        try handle.write(contentsOf: Data("{\"name\":\"途中で".utf8))
        try handle.close()
        XCTAssertTrue(tail.append([Row(name: "二", n: 2)]))
        XCTAssertEqual(tail.rows().map(\.n), [1, 2])
    }

    func testCloudLogJoinsWithoutDoubles() {
        let t0 = Date(timeIntervalSince1970: 1_800_000_000.123)
        func entry(_ s: Double) -> CloudLog.Entry {
            CloudLog.Entry(at: t0.addingTimeInterval(s), service: "a", what: "b", work: nil, size: 1)
        }
        // 本体に入れたあと、控えを消す前に落ちた
        XCTAssertEqual(CloudLog.joined([entry(0), entry(1)], [entry(1), entry(2)]).map(\.at), [entry(0), entry(1), entry(2)].map(\.at))
        // 端末の時計が少し戻っても、足した分は消えない
        XCTAssertEqual(CloudLog.joined([entry(5)], [entry(4)]).count, 2)
        XCTAssertEqual(CloudLog.joined([], [entry(1)]).count, 1)
    }

    @MainActor
    func testMergeLogKeepsTheUndoneMarkInTheMainFile() {
        func record(_ id: UUID, undone: Bool?) -> MergeLog.Record {
            var r = MergeLog.Record(date: .now, source: .init(id: "7"), sourceName: "人物7", target: "3", targetName: "人物3", lines: [])
            r.id = id
            r.undone = undone
            return r
        }
        let a = UUID(), b = UUID()
        let list = MergeLog.joined([record(a, undone: true)], [record(a, undone: nil), record(b, undone: nil)])
        XCTAssertEqual(list.map(\.id), [a, b])
        XCTAssertEqual(list[0].undone, true)
    }

    /// 古い控えに戻したら、戻す前に足した分は混ざらない
    @MainActor
    func testRestoringAnOldBackupSetsNewerTailsAside() throws {
        let keep = dir.appendingPathComponent("keep", isDirectory: true)
        try FileManager.default.createDirectory(at: keep, withIntermediateDirectories: true)
        let merges = dir.appendingPathComponent(MergeLog.tailName), uploads = dir.appendingPathComponent(AudioArchive.tailName)
        try Data("a".utf8).write(to: merges)
        try Data("b".utf8).write(to: uploads)
        BackupKeeper.dropNewerTails(restored: ["merges.json", "uploads.json", AudioArchive.tailName], base: dir, keep: keep)
        XCTAssertFalse(FileManager.default.fileExists(atPath: merges.path))
        XCTAssertEqual(try Data(contentsOf: keep.appendingPathComponent(MergeLog.tailName)), Data("a".utf8))
        XCTAssertEqual(try Data(contentsOf: uploads), Data("b".utf8))  // 控えに入っていた分は、戻した物なので残す
    }

    @MainActor
    func testTailStaysWhenItCannotBeSetAside() throws {
        let merges = dir.appendingPathComponent(MergeLog.tailName)
        try Data("a".utf8).write(to: merges)
        // よける先のフォルダが無い（作れなかった）ときは、消さずに残す
        BackupKeeper.dropNewerTails(restored: ["merges.json"], base: dir, keep: dir.appendingPathComponent("nowhere", isDirectory: true))
        XCTAssertEqual(try Data(contentsOf: merges), Data("a".utf8))
    }

    func testCloudLogDropsDoublesInsideTheAddedRows() {
        let t0 = Date(timeIntervalSince1970: 1_800_000_000)
        let rows = (0..<3).map { CloudLog.Entry(at: t0.addingTimeInterval(Double($0)), service: "s", what: "w", work: nil, size: $0) }
        // 2 行足せた所で失敗し、3 行とも足し直した形
        XCTAssertEqual(CloudLog.joined([], [rows[0], rows[1]] + rows).map(\.size), [0, 1, 2])
    }

    // MARK: 再起動のあと、ロックを外す前

    func testOnlyAProtectedFileStopsTheLaunch() throws {
        let missing = dir.appendingPathComponent("missing.json"), plain = dir.appendingPathComponent("plain.json")
        try Data("{}".utf8).write(to: plain)
        XCTAssertFalse(S88Locked.unreadable([missing, plain]))
        // ほかの理由（権限）で開けないときは、起動を止めない
        let denied = dir.appendingPathComponent("denied.json")
        try Data("{}".utf8).write(to: denied)
        try FileManager.default.setAttributes([.posixPermissions: 0], ofItemAtPath: denied.path)
        XCTAssertFalse(S88Locked.unreadable([denied]))
        XCTAssertFalse(S88Locked.unreadable())
    }

    // MARK: 変わっていない日は書かない

    @MainActor
    func testSameDayIsNotRewritten() {
        let t0 = Date(timeIntervalSince1970: 1_800_000_000)
        var talk = ConversationLog.Conversation(start: t0, end: t0.addingTimeInterval(60), docIndex: 0)
        talk.rev = 4
        let day = ConversationLog.Day(conversations: [talk])
        XCTAssertTrue(ConversationLog.sameFrame(day, day))
        var newer = day
        newer.conversations[0].rev = 5
        XCTAssertFalse(ConversationLog.sameFrame(day, newer))
        var written = day
        written.summaryWritten = true
        XCTAssertFalse(ConversationLog.sameFrame(day, written))
        var stale = day
        stale.summaryStale = true
        XCTAssertFalse(ConversationLog.sameFrame(day, stale))
        var removed = day
        removed.removed = [.init(start: t0, rev: 1)]
        XCTAssertFalse(ConversationLog.sameFrame(day, removed))
        XCTAssertFalse(ConversationLog.sameFrame(day, .init()))
    }
}
