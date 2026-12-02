# s51 どのマイクで録ったかを家の PC に送る（2026-12-02）

本人が DJI Mic Mini 2S を買い、受信機を使わず送信機を iPhone に Bluetooth で直接つないだ
（LifeLog の「今のマイク」に `DJI Mic Mini 2S TX-…（Bluetooth のマイク）` と出た）。

## 足りなかったこと

- 家の PC には、外付けのマイクを数える受け口がもうあった（s26 聞2。`POST /jobs` の `mic`。
  `pc/jobqueue.py` が `builtin`・`external`・`airpods`・`bluetooth` を受け、`pc/s26pnight.py` が場面ごとのマイクを比べる）。
- ところがアプリは `mic` を付けて送っていなかった。家の PC では、iPhone のマイクの区切りと DJI の区切りを見分けられず、
  summary.md の「外付けのマイク（聞2）」は「まだ届いていない」のままだった。

## 直したこと

- iPhone で録った区切りを家の PC に送るとき、`mic` を付ける（`MicChoice.jobParam`）。
  - iPhone のマイク → `builtin`
  - USB・受信機・ライン・有線 → `external`
  - Bluetooth で、名前がマイクらしいもの（DJI・RØDE・Hollyland・Lark・mic・マイク）→ `external`
  - Bluetooth で、名前がイヤホンらしいもの → `airpods`（録音には使わないが、念のため）
  - そのほかの Bluetooth（車のハンズフリーなど）→ `bluetooth`
- 1 つの区切りのあいだにマイクが変わった・分からないときは付けない（`ChunkMic`）。家の PC は区切りごとにしか数えられないので、
  混ざった区切りを外付けとして数えないため。
- 時計の区切り（`-w`）には付けない（時計のマイクは変わらない）。

## 確かめ方

- 新しい版で DJI をつないで録ったあと、家の PC の `jobs/<id>.json` の `params.mic` が `external` になっているか。
- 次の夜から、summary.md の s26 の行「外付けのマイク（聞2）」が字数になる（PLAUD と合った字を数えるので、PLAUD がある日だけ）。

## 続き: AirPods がマイクを取る（同じ日）

本人が DJI（Bluetooth）で録りながら AirPods で曲を流すと、曲は AirPods から聞こえたが、「今のマイク」が AirPods に変わった。

- わけ（仮説）: AirPods がつながると iOS がマイクを AirPods に替える。アプリは `preferredInput`（伝えた希望）だけを見て、
  希望が DJI のままなので選び直していなかった（`MicChoice.apply`）。
- 直し:
  1. 実際のマイク（`currentRoute.inputs`）が選んだものと違えば、希望を一度外してから出し直す（`s51.mic.reassert`）。
  2. それでもイヤホンに取られる、または DJI に戻ったが AirPods がつながっているのに音の出口が AirPods でなくなった（曲が DJI に行く）ときは、
     AirPods がつながっているあいだ iPhone のマイクに譲る（`yieldedToEarphones`・`s51.mic.yield`）。AirPods は曲の出口だけにする。
     AirPods が外れたら DJI に戻す。受信機（USB）で録っているときは譲らない。
  - 「今のマイク」には「イヤホンがつながっているあいだの代わり」と出る。
- iOS が「DJI のマイク」と「AirPods の曲」を同時に許すかは、まだ分からない（実機で試す。許せば 1 で済み、許さなければ 2 になる）。

## 続き: ショートカットから iPhone の録音が始まらない（同じ日）

- 本人: どのショートカット（「録音をオンにする」・背面タップ）でも iPhone の録音が始まらず、
  通知「LifeLog が裏にいたので、iOS が録音を始めさせませんでした」（`'!int'`）が出る。曲を止めても、
  「Bluetooth のマイクも使う」をオフにしても同じ。ライブアクティビティは設定でオン。
- 録音中の表示（`RecordingActivity`・Dynamic Island の赤い波）は一度も出ていない＝表示を出せず、そのため iOS が裏からの録音を断っている（仮説）。
- 前は出せなかったわけを捨てていた。今は `RecordingActivity.lastProblem` に残し（設定でオフ／iOS の答え）、
  始められなかったときの 1 行と通知に「録音中の表示を出せませんでした（…）」を足す。数は `s51.la.disabled`・`s51.la.fail.*`。
