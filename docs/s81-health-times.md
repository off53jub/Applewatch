# s81 35-A4 ヘルスケアの時刻つきの値

- 書く場所: ドライブの LifeLog/ヘルスケア/lifelog-signals-times-YYYY-MM-DD.json（1 日 1 ファイル・一度書いたら書き直さない）。
  名前を lifelog-signals- で始めるのは、母艦の今の取り込み（体の記録・端末の合図）が読み飛ばす名前だから。
- 中身（version 1・空の項目は書かない）: env_db（時計が測ったまわりの音の 5 分ごとの平均 dBA）・headphone（イヤホンの区間 start/end/db/max）・
  workouts（type/start/end）・sleep_stages（start/end/stage）。
- 読む許可は前から入っている 4 種類（環境音・イヤホン音・ワークアウト・睡眠）だけ。新しく聞かない。iPhone のマイクは使わない。
- 5 分・5 分の間でつなぐ・firstDay・待つ日数は仮。
