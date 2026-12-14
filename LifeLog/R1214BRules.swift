import Foundation

/// 2026-12-14 外部レビュー 2 回目の直し（家の PC と iPhone をまたぐ分）。画面や通信から切り離した、小さな決まりだけを置く
/// （試験は LifeLogTests/R1214BTests.swift）。幅はどれも仮で、実際の記録で確かめていない。
enum R1214B {
    // MARK: - 20 分待った PC の仕事

    /// PC の列の仕事の様子（HomePC.jobState から）
    enum JobStatus: String, Equatable {
        /// でき上がり（答えは端末の中に置いた）
        case done
        /// PC の列で待っている
        case queued
        /// PC が文字にしている最中
        case working
        /// PC にはまだ無いが、裏で送っている途中（写しがある）
        case staged
        /// PC に無い・つながらない
        case missing
    }

    /// その区切りをどうするか
    enum JobPlan: Equatable {
        /// でき上がりを使う
        case use
        /// 待つ（アプリが前なら少し待ち、裏なら次の機会に）
        case wait
        /// PC に「先に回して」と頼んでから待つ（POST /jobs/<名前>/first）
        case front
        /// 待っている仕事を消せたら、その場で頼み直す（消せなければ頼み直さない）
        case takeOver
        /// PC に仕事が無い。今までどおり
        case none
    }

    /// 前からの「20 分」。これより短く待っている仕事は、ただ待つ
    static let takeOverAfter: TimeInterval = R1214.jobTakeOverAfter
    /// 先に回してもらってもまだ列で待っている（PC が止まっている・列が詰まっている）とき、頼み直しに切り替える長さ（仮）
    static let frontGiveUpAfter: TimeInterval = 60 * 60
    /// 処理中のまま、受け付けからこれだけたった仕事は止まっているとみなし、待たずに端末の中の文字起こしで進む（仮）。
    /// PC の仕事は消さず、頼み直しもしない（処理中で止まった 1 つが、iPhone の取り込みをずっと止めないように）
    static let workingGiveUpAfter: TimeInterval = 6 * 60 * 60

    /// 20 分待った区切りの扱い。前は待ち（queued）と処理中（working）を同じに見て、20 分で消してから頼み直していた。
    /// - でき上がり → 使う
    /// - 20 分未満 → 待つ
    /// - 処理中 → 待つ（消すと、でき上がる答えを捨てる）。受け付けから workingGiveUpAfter たったら、待たずに端末の中で進む
    /// - 待ち → PC が「先に回す」口（features の "jobfront"）を持てば先に回して待つ。持たない PC か、
    ///   先に回しても frontGiveUpAfter 待ったら、消せたときだけ頼み直す
    /// - 送っている途中（PC にまだ無い）→ 20 分で頼み直す（今までどおり）
    static func jobPlan(_ status: JobStatus, waited: TimeInterval, canFront: Bool) -> JobPlan {
        switch status {
        case .done: return .use
        case .missing: return .none
        case .working: return waited < workingGiveUpAfter ? .wait : .none
        case .queued:
            if waited < takeOverAfter { return .wait }
            if canFront, waited < frontGiveUpAfter { return .front }
            return .takeOver
        case .staged:
            return waited < takeOverAfter ? .wait : .takeOver
        }
    }

    /// 頼み直す前に、PC の列の同じ仕事を消した（DELETE /jobs/<名前>?if=queued）答え
    enum DeleteOutcome: Equatable {
        /// 消えた（200）・もう無かった（404）→ 頼み直してよい
        case gone
        /// そのあいだに仕上がっていた（409 status done）→ 頼み直さずに受け取る
        case done
        /// そのあいだに文字にし始めた（409 status working など）→ 頼み直さずに待つ
        case busy
        /// 通信が切れた・答えが読めない・ほかのエラー → 頼み直さない（二重に頼まない・答えを捨てない）
        case failed
    }

    private struct DeleteReply: Decodable { let status: String? }

    static func deleteOutcome(statusCode: Int?, body: Data?) -> DeleteOutcome {
        guard let statusCode else { return .failed }
        switch statusCode {
        case 200, 404: return .gone
        case 409:
            let status = body.flatMap { try? JSONDecoder().decode(DeleteReply.self, from: $0) }?.status
            return status == "done" ? .done : .busy
        default: return .failed
        }
    }

    /// 頼み直してよいのは、PC の列から消えたと確かめられたときだけ
    static func mayRequestAgain(_ outcome: DeleteOutcome) -> Bool { outcome == .gone }

    /// 使い終わった PC の答えを PC から消してよいか。受け取れていて、端末の中に置けた（保存できた）ときだけ
    static func mayDeleteAfterUse(received: Bool, savedOnDevice: Bool) -> Bool { received && savedOnDevice }
}
