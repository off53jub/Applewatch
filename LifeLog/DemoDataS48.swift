#if DEBUG && targetEnvironment(simulator)
import Foundation

// s48（2026-12-02）案件の地図の見本（画面の自動撮影用。S48CaseMapViews.swift）。
// 案件・人・チーム・仕組みはすべて作りもの（実在の人・会社・案件・仕組みではない）。
// 仕事の写し（S27W/work.json）に case_map を足す（installS32A のあと）。
extension DemoData {
    static func installS48(base: URL, now: Date) {
        let cal = Calendar.current
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        func d(_ offset: Int) -> String {
            f.string(from: cal.date(byAdding: .day, value: offset, to: now) ?? now)
        }
        let map = """
        {"case_map": {"version": 1, "as_of": "\(d(0))", "ai_day": "\(d(-2))",
          "card": {"name": "見本の刷新案件", "line": "受入テストの 2 周目。打鍵は 6 割まで進んだ", "state": "mine",
                   "role": "受入テストの取りまとめ（打鍵・指摘の整理）", "phase": "受入テスト",
                   "next": {"name": "2 周目の締め", "day": "\(d(8))"},
                   "numbers": [{"label": "打鍵の消化", "value": "62", "unit": "%"}, {"label": "開いた指摘", "value": "14", "unit": "件"}],
                   "mine": 3, "theirs": 5, "due_soon": 1, "stuck": 1},
          "phases": [{"name": "結合テスト", "from": "\(d(-60))", "to": "\(d(-20))", "firm": true},
                     {"name": "受入テスト", "from": "\(d(-19))", "to": "\(d(30))", "now": true, "firm": false,
                      "exit": ["打鍵の消化 100%", "重い指摘が 0 件"]},
                     {"name": "移行の練習", "from": "\(d(31))", "to": "\(d(50))", "firm": false}],
          "road": [{"name": "1 周目の締め", "day": "\(d(-5))", "firm": true, "done": true},
                   {"name": "2 周目の締め", "day": "\(d(8))", "firm": false, "next": true}],
          "sides": [{"side": "client", "label": "顧客", "teams": [{"name": "見本の業務チーム", "does": "受入の判定",
                       "people": [{"name": "見本田さん", "role": "判定のまとめ役", "with_me": "asked", "mine": 2, "theirs": 0,
                                   "recent": [{"day": "\(d(-1))", "text": "見本の画面の確認を頼まれた"}]}]}]},
                    {"side": "vendor", "label": "ベンダー", "teams": [{"name": "見本の開発チーム", "does": "指摘の直し",
                       "people": [{"name": "見本川さん", "role": "直しの窓口", "with_me": "ask", "mine": 0, "theirs": 4}]}]}],
          "systems": {"nodes": [{"id": "n0", "name": "見本の受付画面", "kind": "system", "side": "vendor", "team": "見本の開発チーム", "test_area": "受付の打鍵", "stuck": true, "open": 3},
                                {"id": "n1", "name": "見本の台帳", "kind": "system", "side": "client", "open": 1},
                                {"id": "n2", "name": "見本の帳票", "kind": "doc", "side": "client"}],
                      "edges": [{"from": "n0", "to": "n1", "what": "受付のデータ", "stuck": true, "why": "見本の項目の受け渡しが決まっていない"},
                                {"from": "n1", "to": "n2", "what": "月末の集計"}]},
          "pillars": [{"name": "テストの進み", "state": "mine", "line": "2 周目の打鍵を進めている", "mine": 2, "theirs": 1,
                       "items": [{"id": "x1", "text": "見本の画面の打鍵を終える", "ball": "me", "who": "見本田さん", "due": "\(d(2))"}],
                       "decided": [{"day": "\(d(-3))", "text": "見本の指摘は次の周で直す", "flipped": false}]}],
          "unknown": ["見本の帳票の持ち主がどのチームか"]}}
        """
        let workURL = base.appendingPathComponent("S27W", isDirectory: true).appendingPathComponent("work.json")
        if let data = try? Data(contentsOf: workURL),
           var board = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
           let extra = (try? JSONSerialization.jsonObject(with: Data(map.utf8))) as? [String: Any] {
            for (key, value) in extra { board[key] = value }
            if let out = try? JSONSerialization.data(withJSONObject: board) {
                try? out.write(to: workURL, options: .atomic)
            }
        }
    }
}
#endif
