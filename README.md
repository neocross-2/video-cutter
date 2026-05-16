# video-cutter

Vrew連携の動画編集時短ツール。4つのモードを同じUIから選べる。

| モード | 用途 | 入力 | 出力 |
|---|---|---|---|
| **モード2: SRT編集 + カット判定 (デフォルト・推奨)** | 書き言葉化・`( )`補完・`[CUT]`を一括 | SRT | `formatted_with_cuts.srt` + `cut_instructions_en.txt` |
| **モード3a: 結合判定** | 連続未完結ブロックの統合候補を `[MERGE-START/MID/END]` で提案 | SRT | `srt_with_merges.srt` + `merge_instructions_en.txt` |
| **モード3b: 改行・分割判定** | 改行を直接適用 + 強調用クリップ分割を `[SPLIT]` で提案 | SRT | `srt_with_layout.srt` + `split_instructions_en.txt` |
| モード1: 動画自動カット | AI判定区間を ffmpeg で自動カット | mp4 + SRT | `cut.mp4` + `cut.srt` |

> **使い分け** — まずモード2でSRT整形+カット判定 → Vrewでカット実行 → モード3aで結合判定 → Vrewで結合実行 → モード3bで改行+分割判定 → Vrewで分割実行 → 仕上げ。モード1は動画ファイル自体を ffmpeg で切り出したい場合のみ。

## モード3a / 3b の役割分担

| 機能 | 実行タイミング | 実行者 |
|---|---|---|
| **結合(モード3a)** | マーカー提案 → 後でVrewエージェントが実行 | Vrewエージェント |
| **改行(モード3b)** | モード3bが出力時に直接実行(SRTに `\n`) | モード3bのAI |
| **クリップ分割(モード3b)** | マーカー提案 → 後でVrewエージェントが実行 | Vrewエージェント |

**指示書はすべて2段階構造** (Step 1: 実行 / Step 2: マーカー削除)。Vrewエージェントが順番に処理することで、削除漏れを防ぐ。

## ワークフロー全体

```
1. Vrewで動画アップ → 無音削除 → SRT出力(original.srt)
   ↓
2. モード2: 整形+カット判定
   出力: formatted_with_cuts.srt + cut_instructions_en.txt
   ↓
3. Shad校正([CUT]マーカー確認)
   ↓
4. Vrewに formatted_with_cuts.srt 読み込み + cut_instructions_en.txt 投入
   → カット実行
   ↓
5. VrewからSRT再エクスポート → cut.srt
   ↓
6. ★モード3a: 結合判定
   入力: cut.srt
   出力: srt_with_merges.srt + merge_instructions_en.txt
   ↓
7. Shad校正([MERGE-*]マーカー確認・修正)
   ↓
8. Vrewに修正済みSRT読み込み + merge_instructions_en.txt 投入
   → エージェント Step 1(結合実行) → Step 2(マーカー削除)
   ↓
9. VrewからSRT再エクスポート → merged.srt
   ↓
10. ★モード3b: 改行・分割判定
    入力: merged.srt
    出力: srt_with_layout.srt + split_instructions_en.txt
    ↓
11. Shad校正(改行・[SPLIT]確認)
    ↓
12. Vrewに修正済みSRT読み込み + split_instructions_en.txt 投入
    → エージェント Step 1(分割実行) → Step 2([SPLIT]削除)
    ↓
13. 仕上げ(画像、エフェクト、サムネ) → 公開
```

## 学習型プロンプト(モード3a / 3b)

モード3a・3b は **固定ルールではなく config.yaml の実例から学習** する設計。

```yaml
merge_examples:
  - description: "主語と述語が分離"
    before: |
      ブロック24: 自分が
      ブロック25: 動いて、バケツ自分で
      ブロック26: バケツを持って水辺まで行けば
    after: |
      ブロック24-26を結合: 自分がバケツを持って水辺まで行けば
    reason: "主語「自分が」と述語が3ブロックに分散"

split_examples:
  - description: "強調したい言葉を独立クリップに"
    before: |
      ブロック4: 今日は給与だけでは人生の選択肢が増えない理由と…
    after: |
      "今日は" (独立)、"給与だけでは\n人生の…" (改行)、"事業投資で…"
      位置指定: splits_at=[3, 25], newlines_at=[10]
    reason: "「今日は」を強調独立、長い説明は改行で2行に"
```

Shadが校正した結果から **「ここを結合してくれて助かった」「ここは違う」のパターンを抽出 → `merge_examples` / `split_examples` に追記** すれば、次回実行時から AI の判定が改善する。

## 前提

- macOS (Apple Silicon 推奨)
- Python 3.11+
- [ffmpeg](https://ffmpeg.org/) (`brew install ffmpeg`) ※モード1で必要
- Anthropic API キー

## セットアップ

```bash
cd ~/Documents/Claude/video-cutter
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# .env に ANTHROPIC_API_KEY= を貼る
```

## 起動

```bash
source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

ブラウザで http://localhost:8000 を開く。デフォルトは **モード2 (SRT編集 + カット判定)**。

## 使い方

### モード2 (SRT編集 + カット判定)

1. 「SRT編集 + カット判定」を選択(初期ON)
2. SRTドロップ → 「処理開始」
3. 30〜60秒後、`( )` 補完一覧と `[CUT]` 削除候補一覧を確認 → Vrewへ

### モード3a (結合判定)

1. 「結合判定 (モード3a)」を選択
2. SRT(モード2 + Vrewカット実行後を推奨)をドロップ → 「処理開始」
3. 完了画面で:
   - 結合候補グループ数(青)
   - 各グループの内訳: `#24 / #25 / #26 を1クリップに結合 — 主語と述語が分離`
   - 2つのダウンロードボタン
   - 「次のステップ」案内
4. **Shadの校正:** `srt_with_merges.srt` を開いて `[MERGE-START/MID/END]` を確認・修正
5. Vrewのプロジェクトに修正済みSRT読み込み + `merge_instructions_en.txt` をエージェントに投入
6. エージェントが **Step 1: 結合実行 → Step 2: マーカー削除** を順次実行
7. 結合実行後のSRTを再エクスポート → モード3bへ

**`srt_with_merges.srt` の例:**

```
24
00:01:03,510 --> 00:01:04,370
自分が
[MERGE-START]

25
00:01:04,370 --> 00:01:07,860
動いて
[MERGE-MID]

26
00:01:07,860 --> 00:01:10,000
バケツを持って水辺まで行けば
[MERGE-END]
```

### モード3b (改行・分割判定)

1. 「改行・分割判定 (モード3b)」を選択
2. SRT(モード3a + Vrew結合実行後を推奨)をドロップ → 「処理開始」
3. 完了画面で:
   - 改行 N 箇所(SRT直接適用済み)
   - `[SPLIT]` 分割候補 M ブロック(紫)
   - 2つのダウンロードボタン
   - 「次のステップ」案内
4. **Shadの校正:** `srt_with_layout.srt` で改行 / `[SPLIT]` を確認・修正
5. Vrewに修正済みSRT読み込み + `split_instructions_en.txt` をエージェントに投入
6. エージェントが **Step 1: 分割実行 → Step 2: [SPLIT]削除** を順次実行

**`srt_with_layout.srt` の例:**

```
4
00:00:06,010 --> 00:00:13,140
今日は[SPLIT]給与だけでは人
生の選択肢が増えない理由と事業[SPLIT]投資でストック所得を得ると
```

(位置3で `[SPLIT]`、位置10で改行、位置25で `[SPLIT]` を挿入した結果)

### モード1 (動画自動カット)

mp4 + SRT を両方ドロップ → AI判定区間を ffmpeg で自動カット → `cut.mp4` + `cut.srt`。

## 出力ファイル

| モード | ディレクトリ | ファイル |
|---|---|---|
| モード2 | `output/{ts}_{name}_formatted/` | `formatted_with_cuts.srt` + `cut_instructions_en.txt` + `original.srt` |
| モード3a | `output/{ts}_{name}_merges/` | `srt_with_merges.srt` + `merge_instructions_en.txt` + `original.srt` |
| モード3b | `output/{ts}_{name}_layout/` | `srt_with_layout.srt` + `split_instructions_en.txt` + `original.srt` |
| モード1 | `output/{ts}_{name}/` | `cut.mp4` + `cut.srt` + `original.srt` |

## API エンドポイント

| エンドポイント | モード | UI |
|---|---|---|
| `POST /upload` (mp4 + srt) | 1 (動画自動カット) | ✅ |
| `POST /format-srt` (srt) | 2 (SRT編集 + カット判定) | ✅ |
| `POST /merge-srt` (srt) | 3a (結合判定) | ✅ |
| `POST /split-srt` (srt) | 3b (改行・分割判定) | ✅ |
| `POST /layout-srt` (srt) | 旧モード3 (字幕レイアウト調整・統合版) | ❌ 後方互換のみ |
| `POST /detect-cuts` (srt) | 旧モード3 (カット判定単独) | ❌ 後方互換のみ |
| `GET /status/{job_id}` | ジョブ進捗 | (ポーリング用) |
| `GET /download?path=...` | ファイルDL(workspace内のみ) | ✅ |
| `POST /open_folder` | macOS で出力フォルダを Finder で開く | ✅ |

旧モード3 (`srt_layout.py`, `srt_cutter.py`) はモジュールごと残置・APIも残置。UIから外しただけ。

## 設定変更 (config.yaml)

| キー | 用途 |
|---|---|
| `merge_prompt` | モード3a の結合判定プロンプト(実例参照型) |
| `merge_examples` | モード3a の学習データ。`description` / `before` / `after` / `reason` の dict 配列 |
| `split_prompt` | モード3b の改行・分割判定プロンプト(実例参照型、位置指定) |
| `split_examples` | モード3b の学習データ |
| `format_prompt` | モード2 の編集ルール(レベル1〜3 + Shad実例) |
| `corrections` | モード2 の誤変換辞書 |
| `cut_prompt` | モード1 の動画カット判定 |
| `claude_model` | 使用モデル(デフォルト `claude-sonnet-4-5`) |
| `layout_prompt` / `cut_judgment_prompt` | (旧モード3/後方互換) |

## モード3a / 3b の安全装置

**モード3a (結合):**
- 連続でないindices(例: `[2, 4]`)→ 無視
- 重複(例: `[2,3]` と `[3,4]`)→ 後者を無視
- 1要素以下のindices → 無視
- 範囲外indices → 無視

**モード3b (改行・分割):**
- 位置 0 / `len(text)` / 範囲外 / 負数 → 無視
- 同じ位置に newline と split → SPLIT を優先
- 存在しないブロック番号 → 無視
- 改行や分割の指定が無いブロック → 元のまま

## 時刻保持の仕組み

モード2/3a/3b では Claude には `{index, text}` しか渡さず、タイムスタンプは Python 側で元のSRT文字列をそのまま再利用。**float変換を挟まないので 1ms もズレない**。BOM付きUTF-8・CRLF改行は自動吸収。

## 方針変更の経緯

**2026-04**:
1. Whisper自前文字起こし → Vrewの方が精度高いので廃止
2. 完全自動カット (モード1)
3. SRT編集 (モード2 v3): AI=編集者 / Shad=校正者
4. カット判定 (旧モード3) → モード2に統合
5. 字幕レイアウト調整 (旧モード3) → 結合と改行・分割の混在で複雑化
6. **モード3a / 3b に分割**: 結合判定と改行・分割判定を別モードに。両方とも2段階指示書(Step 1: 実行 / Step 2: マーカー削除)で削除漏れを防ぐ。AIは固定ルールではなく `*_examples` から学習する設計に

## トラブルシューティング

- **モード3a で結合候補が0件**: `merge_examples` を増やす、または「結合は控えめに」のトーンを弱める
- **モード3a で連続でないindicesが出る**: ログに `skip non-consecutive merge` が出る。プロンプトで「連続したブロック番号のみ」を強調済み
- **モード3b で位置がズレる**: ログを確認。位置はテキスト中の `\n` も1文字としてカウントする仕様
- **モード3b の改行が多すぎ/少なすぎ**: `split_examples` を追加調整
- **Vrewエージェントが Step 2 を忘れる**: 指示書末尾の「Do not consider the task complete until…」を強調 / 再投入

## テスト観点

### モード3a (結合判定)
- [ ] `srt_with_merges.srt` + `merge_instructions_en.txt` が出力される
- [ ] 2クリップ結合で `[MERGE-START]` `[MERGE-END]`、3+クリップで `[MERGE-MID]` も入る
- [ ] ブロック番号・時刻が元と完全一致
- [ ] 連続でないindicesは無視される
- [ ] 重複グループ(同じindexが複数グループに)は後者を無視
- [ ] 指示書に Step 1 と Step 2 が明示
- [ ] Verification セクション含む

### モード3b (改行・分割判定)
- [ ] `srt_with_layout.srt` + `split_instructions_en.txt` が出力される
- [ ] 改行が `\n` として SRT 内に直接挿入される
- [ ] `[SPLIT]` がテキスト内に位置指定通り埋め込まれる
- [ ] ブロック番号・時刻が元と完全一致
- [ ] 範囲外位置は無視
- [ ] 指示書に Step 1 と Step 2 が明示

### モード1 / モード2 (既存) — 非破壊
- [ ] `/upload` で mp4+srt → `cut.mp4` + `cut.srt`
- [ ] `/format-srt` で `formatted_with_cuts.srt` + `cut_instructions_en.txt`、`[MERGE→N]` 出力なし
- [ ] `/layout-srt` (旧モード3 後方互換) も動作
- [ ] `/detect-cuts` (旧モード3 後方互換) も動作
