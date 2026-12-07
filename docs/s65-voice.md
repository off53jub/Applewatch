# s65 声 → 人の決め方を家の PC 側で作り直す（第 1 段・2026-12-07）

第 1 段は「試験セットを固定 → 新しい決め方を影で作る → 同じ物差しで前後を測る」まで。
本番の記録・サーバ・アプリにはまだつながない。下の「つなぎ方」は案で、作っていない。

## 1. 今回作ったもの

| ファイル | 役目 |
|---|---|
| `pc/tools/voice_testset.py` | 試験セット voice-v1 を作る（Python 3.11）。記録の行と PLAUD の話し手を `s52speakers.pair` と同じ決まりで結び、使える録音の元の m4a を写す。`index.json`・`names.json` を書く |
| `pc/tools/voice_embed.py` | 試験セットの行ごとに声の特徴を取る（Python 3.12 で LifeLogPC.exe の `_internal` の sherpa_onnx・av を借りる）。`--model` 1 つで別のモデルに替えられる。続きから取れる |
| `pc/tools/voice_eval.py` | 物差し。「行 → 札（と候補）」の表を受け取り、組の適合・再現・F1、違う人を同じ札、本人の適合・再現、長さ別・機械別、分からないの割合、決めた行の当たり、候補の上位 1／3 の当たりを出す。`--app` で今のアプリの札を測る |
| `pc/s65voice.py` | 新しい決め方（numpy だけ・純粋な関数）。サーバは import しない |
| `pc/tools/voice_shadow.py` | s65voice を試験セットの上で動かす（調整用で選ぶ `sweep`・`grid`、試験用で測る `run`） |
| `pc/v65checks_voice.py` | 作り物の特徴での確かめ（`v37checks_s37v.py` から呼ぶ） |

試験セット（git には入れない）: `%LOCALAPPDATA%\LifeLogPC\testset\voice-v1\`
- `index.json`: 行 9,920（52 録音・22 日）。音声が残っていた行 7,314、特徴を取れた行 7,313。
  行ごとに line_id・日・PLAUD のファイル名・録音・話者・時刻・長さ・機械・その時点のアプリの札（sid・名前・speakerDoubt・heardSpeakerID）・音声の場所・half。
- 分け方: **日を単位に日付順で交互**（最初の日が tune＝調整用、次が test＝試験用）。録音の偶数・奇数で分けると同じ日が両方に入り、登録の声に試験の日が混ざるため、日で分けた。
- `names.json`: 弱い正解（PLAUD の組の札の 6 割以上・5 行以上が同じ名前）。97 組（うち本人 43 組・ほかの人 10 人）。
- `audio/`: 元の m4a の写し 2,245 個・885 MB。`emb/campp/`: CAM++ poolfix1 の特徴（本番の保存と同じ値になることを前の担当が確かめ済み）。

## 2. 新しい決め方（s65voice）

1. 会話ごとに、**3 秒以上の行だけ**で固まりを作る（平均つなぎ・cos 距離 0.45 で切る）。
2. 3 秒未満の行には札を付けない。近い固まりと近さを `near` に置くだけ。
   - 前後の長い行が同じ固まりで間が短いときに入れる決まりも試したが、入れた短い行の 22〜27% が違う人だった（全体は 9%）。そのため既定では入れない（`NEIGHBOR_GAP = 0`）。
3. 固まり → 人: 固まりの平均を、登録の声（人ごとの平均・機械別）と比べる。人を決めるのは次のときだけ。
   - 1 位が 0.6 以上（本人は 0.7 以上）で、2 位との差が 0.05 以上。
   - 1 つの会話で 1 人は 1 つの固まりまで。
4. 決めない固まりは「この会話の人 A・B…」のまま、上位 3 人と近さを `cands` に付ける。
5. 本人の登録は機械別で、さらに 2 つに小分けする（いちばん近いほうと比べる）。声の大きさは使わない。

書き出し（行ごと）: `{line_id, cluster, decided, person, cands:[{person, score}×3], near?}`

## 2b. 測った数（試験用の半分・特徴を取れた 2,824 行・21 録音）

| | 組の適合（中央値） | 組の F1（中央値） | 違う人を同じ札 | 札あり | 分からない（人を決めない） | 決めた行の当たり | 候補 上位1／上位3 | 本人 適合／再現 |
|---|---|---|---|---|---|---|---|---|
| 前（今のアプリ） | 0.534 | 0.552 | 31.5% | 85% | 33% | 0.905（甘い） | なし | 0.55／0.63 |
| 入口だけ（固まりのみ・0.45） | 0.863 | 0.437 | 7.1% | 63% | 100% | — | — | — |
| 新（おすすめ C） | 0.852 | 0.603 | 11.9% | 63% | 72% | 0.893 | 0.65／0.83 | 0.66／0.29 |

しきい値の釣り合い（試験用・会話単位）:

| 点 | 切り | 人を決める下限・差（本人） | 組の適合 | F1 | 違う人を同じ札 | 分からない | 決めた行の当たり | 本人 適合／再現 |
|---|---|---|---|---|---|---|---|---|
| A | 0.50 | 0.5・0（0.5） | 0.808 | 0.682 | 15.4% | 53% | 0.728 | 0.67／0.39 |
| B | 0.50 | 0.6・0.05（0.7） | 0.846 | 0.682 | 13.3% | 70% | 0.891 | 0.64／0.29 |
| **C（おすすめ）** | 0.45 | 0.6・0.05（0.7） | 0.852 | 0.603 | 11.9% | 72% | 0.893 | 0.66／0.29 |
| D | 0.40 | 0.65・0.1（0.8） | 0.867 | 0.505 | 7.5% | 79% | 0.906 | 0.62／0.16 |
| C で本人を決めない | 0.45 | 0.6・0.05（—） | 0.863 | 0.519 | 7.2% | 84% | 0.862 | —／0 |

会話の単位を PLAUD の録音にすると（本番には無い切れ目）、入口だけで F1 0.72・適合 0.86。アプリの会話の切れ目で同じ人が別の札に割れる分が、再現の差になっている。

## 3. つなぎ方の案（書くだけ・作っていない）

### いまの流れ（コードで確かめた分）

- 最終の札を決めるのは iPhone の `SpeakerLabeler.label()` だけ（`LifeLog/SpeakerLabeler.swift`）。主な段は次のとおり。
  - FluidAudio のまとめ → 人と近さを比べる → 割り当て → 新しい人物N（`allocateID`）。
  - 大きい声を本人に寄せる加点 `loudSelfBonus = 0.06` がある。今回の測りでは、時計で「いちばん大きい固まり＝本人」は 40% しか当たらなかった。
  - 行への札は `Pipeline.speakerNames`（行と重なりのいちばん長い区間の人）、`ChannelHint.apply` で付ける。
- PC は札を決めない。PC の口は次のとおり。
  - `POST /speakers`: 区間ごとの特徴（`lifelog_pc.py`）。
  - `GET /speaker-check`: 見比べ（`voices.py`）。アプリでは `CrossCheck.applyPCSpeakerCheck` が受け、`pc.speakerChecked`・`pc.speakerDiffer` を数える。食い違うと `markSpeakerDoubt(s)` で行の `speakerDoubt` に印を付けるだけで、札は変えない。
  - `GET /speaker-doubts`・`GET /same-person`・`GET /edits`。
- 「PC 先入れ」（`PCFirst.swift`・`Pipeline.applyPCFirst`）は文字だけを先に入れる道。
  - 話者は、音声が届いてから `Pipeline.labelPCFirstSpeakers` がアプリの `speakerNames` で付ける（`pcFirst.speakers` はその行数）。
  - つまり PC 先入れでも札はアプリが決めている。
- 札のあとから直す段（アプリ）は次のとおり。
  1. `Conversations.tagBroadcast`（放送の行）
  2. `Pipeline.consolidateSpeakers`（会話ごとの名無しまとめ）
  3. `Pipeline.tidyUnnamedVoicesIfDue`（夜の名無し整理・iPad の寄せ）
  4. `CrossCheck.applyPCSpeakerCheck`（疑いの印）
  5. `SamePerson`（手で同じ人）
  6. `SamePersonAuto.autoMergeSamePerson`（自動で同じ人）
  7. `Pipeline.fixSpeaker`（手で直す）
  8. `PCRecords` の `GET /edits` kind "speaker"（PC からの直し。中身は `fixSpeaker` の `.line`）
  9. `S53MediaRules` → `markMedia`（放送の印）
  - ほかに PC 先入れの話者付け・S29N の名前付けがある。
  - PC 側の `s52speakers`・`s57unify`・`selflines`・`splitcand` は案や候補を作るだけで、アプリの札は変えない。

### いちばん小さい道（案）

1. **PC が会話ごとに決める（夜・影のまま始める）**
   - 夜の重い時間（`heavy_ok`）に、`voices/<日>.npz` の特徴で s65voice を動かす。
   - 結果は `HOME/s65voice/<日>.json`（行の鍵 audio・offset と、cluster・decided・person・cands）に置く。
   - 最初の 1〜2 週間はアプリに渡さず、`quality-daily.json` に数だけ載せる。
   - 会話の単位はアプリの会話（日｜会話の番号）。ただし PLAUD の録音単位で切ったほうが再現がずっと高い（下の表の「録音単位」）。そのため、間の短い会話を 1 つの単位にまとめるかどうかを次に測る。
2. **決めた人だけ渡す**
   - 渡し方は、すでにある `GET /edits` の kind "speaker"（`records.RecordStore.make_edit` → アプリの `PCRecords` → `fixSpeaker(scope: .line)`）を使う。
   - この口は「記録にもう出てくる名前だけ」「base が変わっていたら当てない」決まりがある。そのため、違う人を同じ人にする危険が小さい。
   - 欠点: 1 行ずつで、声も覚え足す（`teach`）。数が多いので、行の束で送る種類を足すか、覚え足しを止める旗が要る（`PCEdit` に足す）。
3. **決めない固まりと候補**
   - 新しい GET（例 `GET /voice-cands?day=`・features に "s65voice"）で `{day, line_time, cluster, cands}` を渡す。
   - アプリでは行に `speakerDoubt` と同じ扱いで「候補あり」の印を置く。画面は `VoiceClues.NameCandidate`（名前・理由・点）に「声が近い（0.63）」という理由で混ぜる。
   - 表示の部品 `NameCandidateRow` をそのまま使う（`PersonView`・`UnnamedVoicesView`）。
   - 行の `speakerDoubt`（`Conversations.swift` の `Line.speakerDoubt`）は「もう片方のモデルが言う人の番号」なので、1 位の人をそこに入れるのが最小。
   - 上位 3 人と近さを持たせるなら、`Line` に `speakerCands: [String: Float]?` を足す（`SyncSafety` の守りにも足す）。
4. **アプリで止める段（PC の札が来た会話だけ）**
   - 止める:
     - 2 `consolidateSpeakers`（PC がもう会話ごとにまとめている）
     - 6 `autoMergeSamePerson`（自動で人どうしをまとめるのは「違う声を同じ人に」の元）
     - 4 `applyPCSpeakerCheck` の疑いの印（同じ PC の見立てと二重になる）
     - `loudSelfBonus`（その会話では使わない）
   - 残す: 1（放送）・7（手で直す）・8（PC からの直し）・9（放送の印）・5（手で同じ人）
     - 手の直しは本人の操作なので残す。
   - 3 `tidyUnnamedVoicesIfDue` は、PC の札が付いた行の人物N には手を出さない、という条件を足す。

## 4. 確かめていないこと（仮説）

- 正解は PLAUD の話し手分けで、人の名前・本人の組はアプリの札から作った弱い正解。
  - そのため、アプリの「決めた行の当たり」（0.90 前後）は甘く出ている（自分の札で自分を採点している）。
  - 本人の適合・再現も、本人の組の決め方がアプリの me に寄りかかっている。
- 本人は調整用（1 日抜き）では本人と決めた行の適合 0.82 だったが、試験用では 0.66 に下がった。
  - 本人と決めた固まりの中で、ほかの人が混ざる割合が 36% あった。
  - 日による差か、本人の組の正解が揺れているのかは分けられていない。
- 音声が消えていた分: 12/4・12/5 の時計の音声、11/11 の一部。結べた行のうち 2,606 行。
