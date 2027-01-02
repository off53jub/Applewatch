import AVFoundation
import FluidAudio
import Foundation

// s88（2027-01-02）: iPhone の書き込みを減らす。docs/s88-fewer-writes.md
// MetricKit の番地を dSYM で関数名に直すと、書いていた時間の 25〜33% は、話者の聞き分けの部品が
// 区切りの音を生の数字（1 秒 64KB）にして一時ファイルに置く所だった。残りは、少し変わるたびに帳を丸ごと書き直す所。

// MARK: - 音をファイルに広げずに渡す

enum S88Samples {
    /// これより長い音は、メモリを使いすぎないよう今までどおり部品に任せる（秒。16kHz で約 38MB）
    static let longest: TimeInterval = 600

    /// 音のファイルを 16kHz・1 チャンネルの数字の並びにする。
    /// 部品（FluidAudio 0.17.7 の AudioSourceFactory.streamConvert）と同じ読み方・同じ変換・同じかたまりの大きさなので、
    /// 中身は 1 つも変わらない（S88WritesTests で部品の出す物と比べる）。読めない・長すぎるときは nil（部品に任せる）
    static func load(_ url: URL, rate: Double = 16_000, longest: TimeInterval = S88Samples.longest) -> [Float]? {
        guard let file = try? AVAudioFile(forReading: url) else { return nil }
        let from = file.processingFormat
        guard from.sampleRate > 0, Double(file.length) / from.sampleRate <= longest,
              let to = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: rate, channels: 1, interleaved: false),
              let converter = AVAudioConverter(from: from, to: to) else { return nil }
        let frames: AVAudioFrameCount = 16_384
        let outFrames = max(1024, AVAudioFrameCount((Double(frames) * rate / from.sampleRate).rounded(.up)))
        guard let input = AVAudioPCMBuffer(pcmFormat: from, frameCapacity: frames),
              let output = AVAudioPCMBuffer(pcmFormat: to, frameCapacity: outFrames) else { return nil }
        let state = State(file: file, buffer: input)
        var samples: [Float] = []
        samples.reserveCapacity(Int(Double(file.length) * rate / from.sampleRate) + 1024)
        while true {
            output.frameLength = 0
            var problem: NSError?
            let status = converter.convert(to: output, error: &problem) { _, status in state.next(status) }
            if problem != nil || state.failed { return nil }
            let n = Int(output.frameLength)
            if n > 0 {
                guard let data = output.floatChannelData?.pointee else { return nil }
                samples.append(contentsOf: UnsafeBufferPointer(start: data, count: n))
            }
            if status == .endOfStream { return samples }
            if status == .error { return nil }
        }
    }

    #if DEBUG
    /// 試験用: 部品が一時ファイルに書く数字（load と 1 つも違わないことを確かめる）
    static func fromLibrary(_ url: URL, rate: Int = 16_000) throws -> [Float] {
        let (source, _) = try AudioSourceFactory().makeDiskBackedSource(from: url, targetSampleRate: rate)
        defer { source.cleanup() }
        var out = [Float](repeating: 0, count: source.sampleCount)
        try out.withUnsafeMutableBufferPointer { p in
            if let base = p.baseAddress { try source.copySamples(into: base, offset: 0, count: p.count) }
        }
        return out
    }
    #endif

    /// 変換の部品が「次の音」を取りに来る所（convert の中から、その場で呼ばれるだけ）
    private final class State: @unchecked Sendable {
        let file: AVAudioFile
        let buffer: AVAudioPCMBuffer
        var done = false
        var failed = false

        init(file: AVAudioFile, buffer: AVAudioPCMBuffer) {
            self.file = file
            self.buffer = buffer
        }

        func next(_ status: UnsafeMutablePointer<AVAudioConverterInputStatus>) -> AVAudioBuffer? {
            if !done {
                let left = AVAudioFrameCount(min(max(0, file.length - file.framePosition), Int64(buffer.frameCapacity)))
                do {
                    if left > 0 { try file.read(into: buffer, frameCount: left) } else { buffer.frameLength = 0 }
                } catch {
                    failed = true
                    buffer.frameLength = 0
                }
                if buffer.frameLength > 0 {
                    status.pointee = .haveData
                    return buffer
                }
                done = true
            }
            status.pointee = .endOfStream
            return nil
        }
    }
}

// MARK: - 足した分だけを書く

/// 足していくだけの帳のうち、まだ本体（今までの形のファイル）に入れていない分。1 行に 1 つの JSON。
/// 本体を丸ごと書き直す代わりに、足した行だけを後ろに書く。行が limit を超えたら、呼ぶ側が本体を書き直して clear する。
/// 本体の形は変えないので、前の版のアプリも本体は読める（足した分が見えないだけ）。
struct S88Tail<Row: Codable>: Sendable {
    let url: URL
    let limit: Int

    /// 足してある分（書きかけで切れた行は飛ばす）
    func rows() -> [Row] {
        guard let data = try? Data(contentsOf: url) else { return [] }
        let decoder = JSONDecoder()
        return data.split(separator: 0x0A).compactMap { try? decoder.decode(Row.self, from: Data($0)) }
    }

    /// 後ろに足す。書けなければ false（呼ぶ側は本体を書き直す）
    func append(_ rows: [Row]) -> Bool {
        guard !rows.isEmpty else { return true }
        let encoder = JSONEncoder()
        var data = Data([0x0A])  // 前の行が書きかけで切れていても、次の行は読めるように
        for row in rows {
            guard let line = try? encoder.encode(row) else { return false }
            data.append(line)
            data.append(0x0A)
        }
        if !FileManager.default.fileExists(atPath: url.path) {
            do { try data.write(to: url, options: .atomic) } catch { return false }
            return true
        }
        guard let handle = try? FileHandle(forWritingTo: url) else { return false }
        defer { try? handle.close() }
        do {
            try handle.seekToEnd()
            try handle.write(contentsOf: data)
        } catch { return false }
        return true
    }

    /// 本体に入れ終わった
    func clear() { try? FileManager.default.removeItem(at: url) }
}

// MARK: - 再起動のあと、まだ一度もロックを外していないとき

/// iPhone を再起動して一度もロックを外していないあいだは、アプリのファイルも設定も読めない。
/// このあいだに裏で起こされると（位置・見えない通知など）、帳を「空」と読み、ロックが外れたあとに空の帳で上書きしうる。
/// 読めないと分かったら何もせずに終わる（次に起こされたときか、本人が開いたときに、ふつうに始まる）。
enum S88Locked {
    /// 帳があるのに、守りのせいで開けない（EPERM）ときだけ true。無い・ほかの理由で開けないときは false（起動を止めない）
    static func unreadable(_ urls: [URL] = stores) -> Bool {
        urls.contains { url in
            let fd = open(url.path, O_RDONLY)
            if fd >= 0 {
                close(fd)
                return false
            }
            return errno == EPERM
        }
    }

    static var stores: [URL] {
        ["people.json", "merges.json", "uploads.json", "misheard.json"].map { URL.applicationSupportDirectory.appendingPathComponent($0) }
    }
}
