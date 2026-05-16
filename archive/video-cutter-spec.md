# video-cutter 要件定義書 (完全自動版)

## プロジェクト概要

YouTube/TikTok向け動画編集の時短ツール。
mp4動画を入れると、高精度な日本語文字起こし → AIが削除・編集候補提案 → 
AIが承認 → ffmpegでカット → カット済みmp4 + SRTを出力する
ローカルWebアプリ。

出力したmp4とSRTはVrewに投入して仕上げ工程に回す前提。

**元動画は必ず保持されるため、カット結果が気に入らなければ
元動画からやり直せる。人間の承認プロセスは不要。**

## 開発環境

- OS: macOS (Apple Silicon M3)
- RAM: 16GB
- 作業ディレクトリ: `~/projects/video-cutter`
- Python: 3.11以上

## 技術スタック

| 領域 | 採用技術 | 理由 |
|---|---|---|
| 文字起こし | faster-whisper (large-v3) | 日本語精度最高、ローカル実行で無料・無制限 |
| 削除候補抽出 | Anthropic Claude API (sonnet-4.5) | 文脈理解で言い直し・冗長部を判定 |
| 動画処理 | ffmpeg | カット、音声抽出、SRT時刻調整 |
| バックエンド | Python (FastAPI) | Whisper実行と統合しやすい |
| フロントエンド | プレーンHTML + Vanilla JS | UIはアップロードと進捗表示のみ |
| サーバー起動 | uvicorn (localhost:8000) | シンプル |

## ディレクトリ構成

```
~/projects/video-cutter/
├── app/
│   ├── main.py              # FastAPIエントリポイント
│   ├── pipeline.py          # 全処理を統括
│   ├── transcribe.py        # Whisper文字起こし
│   ├── ai_cutter.py         # Claude APIで削除候補抽出
│   ├── video_ops.py         # ffmpeg操作(音声抽出、カット)
│   └── srt_ops.py           # SRT生成・時刻調整
├── static/
│   ├── index.html           # アップロード + 進捗表示のみ
│   ├── app.js
│   └── style.css
├── workspace/               # 作業領域(gitignore)
│   ├── input/               # アップロードされた動画
│   ├── audio/               # 抽出した音声(処理後に削除)
│   └── output/              # カット済み動画とSRT(ここに結果が溜まる)
├── config.yaml              # 固有名詞辞書、削除基準プロンプト
├── .env                     # ANTHROPIC_API_KEY
├── requirements.txt
└── README.md
```

## パイプライン詳細 (完全自動)

### 処理フロー

```
[mp4アップロード]
    ↓
[1] 音声抽出 (ffmpeg)
    ↓
[2] Whisper large-v3で文字起こし + SRT生成(オリジナル版)
    ↓
[3] Claude APIで削除候補JSON取得
    ↓
[4] 削除候補を自動適用 → カット対象区間を算出
    ↓
[5] ffmpegで動画カット
    ↓
[6] SRT時刻を再計算して新SRT出力
    ↓
[完了] workspace/output/ にmp4とSRTを保存
```

### ステップ1: 音声抽出

```python
# video_ops.py
def extract_audio(mp4_path: str) -> str:
    """mp4から16kHz mono wavを抽出"""
    output_path = mp4_path.replace('.mp4', '.wav')
    subprocess.run([
        'ffmpeg', '-i', mp4_path,
        '-vn', '-acodec', 'pcm_s16le',
        '-ar', '16000', '-ac', '1',
        output_path, '-y'
    ])
    return output_path
```

### ステップ2: Whisper文字起こし + SRT生成

```python
# transcribe.py
from faster_whisper import WhisperModel

def transcribe(audio_path: str, initial_prompt: str) -> list:
    """large-v3で文字起こし、単語タイムスタンプ付き"""
    model = WhisperModel(
        "large-v3",
        device="cpu",
        compute_type="int8"  # M3 16GB向け軽量化
    )
    segments, info = model.transcribe(
        audio_path,
        language="ja",
        initial_prompt=initial_prompt,
        word_timestamps=True,
        vad_filter=True,  # 無音区間スキップ
    )
    return list(segments)
```

**固有名詞辞書(config.yaml):**
```yaml
initial_prompt: |
  以下は日本語のビジネス・投資・副業系動画の文字起こしです。
  話者はシャド(アラン)。次の固有名詞が頻出します:

  投資: オルカン、新NISA、iDeCo、S&P500、インデックスファンド、
        投資信託、ポートフォリオ、資産形成

  HR: 特定技能、技人国、有料職業紹介、登録支援機関、
      JAC、建設技能人材機構、バングラデシュ、ベンガル

  事業: 個別コンサル、コミュニティ、カリキュラム、ファネル、
        0→1、法人設立、廃業、税理士

  経済: 実質賃金、デフレ、インフレ、GDP、インバウンド、
        DX、GX、春闘

  ツール: Cowork、Claude Code、LINE Harness、Cloudflare、
         Vrew、CapCut、Canva、Dify、Whisper、ffmpeg、Stripe、
         QuickTime、Continuity Camera、Gemini、ココナラ、note、
         クラウドワークス、ランサーズ、タイミー

  キャラ: 九条サラ

  サイト: nitiban-worldmoney
```

**注**: Whisperのinitial_promptは224トークン上限。超過分は
後半から切り捨てられる。実運用で精度が低い語があれば、
config.yamlを編集して優先度を調整する。

オリジナルSRTは `workspace/output/{filename}_original.srt` として保存(デバッグ・比較用)。

### ステップ3: 削除候補抽出

```python
# ai_cutter.py
def suggest_cuts(srt_content: str) -> list[dict]:
    client = anthropic.Anthropic()
    message = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=4096,
        messages=[{
            "role": "user",
            "content": CUT_PROMPT.format(srt=srt_content)
        }]
    )
    result = json.loads(message.content[0].text)
    return result["cuts"]
```

**削除判定プロンプト(config.yaml):**
```yaml
cut_prompt: |
  以下はYouTube/TikTok用動画の文字起こしSRTです。
  視聴者にとってテンポが良くなるよう、削除すべき箇所を
  提案してください。

  削除基準:
  - 収録テイクの繋ぎ発話(「よろしくお願いします」「どうぞ」等の独白)
  - 明らかな言い直し・重複(同じ内容が連続して出る場合は後者を残す)
  - 長すぎる沈黙・無言区間(3秒以上)
  - 本筋から逸れた脱線
  - 言い淀み「えーっと」「あのー」が連続する箇所
  - 意味のない相槌や独り言

  重要: 迷ったら残す方を選んでください。
  元動画は保持されるので、過剰なカットは修正できますが、
  自然な流れを壊すと後で再作業が必要になります。

  出力形式(JSONのみ、説明文なし):
  {
    "cuts": [
      {
        "start_block": 13,
        "end_block": 14,
        "start_time": "00:00:27,570",
        "end_time": "00:00:35,040",
        "reason": "収録テイクの隙間"
      }
    ]
  }

  SRT:
  {srt}
```

**注: confidenceの分類はやらない**(自動適用のためhigh相当のみ出力させる)。
基準を「迷ったら残す」に寄せて、Claudeに保守的に判定させる。

### ステップ4-5: カット適用とffmpeg実行

```python
# video_ops.py
def cut_video(mp4_path: str, cuts: list[dict], output_path: str) -> None:
    """
    削除区間を除外してmp4を再生成。
    残す区間を算出 → ffmpegのconcat demuxerで結合。
    """
    # 1. 全体の長さを取得
    # 2. 削除区間から「残す区間」のリストを算出
    # 3. 各残す区間をffmpegで切り出し(temp files)
    # 4. concat demuxerで結合
    # 5. tempファイル削除
```

### ステップ6: SRT時刻調整

```python
# srt_ops.py
def adjust_srt(
    original_srt: list,
    cuts: list[dict],
    output_path: str
) -> None:
    """
    カット区間に含まれないブロックだけ残し、
    時刻をカット分差し引いて再計算。
    """
```

## UI要件 (最小限)

**index.html は3画面だけ:**

1. **アップロード画面**
   - 大きなドラッグ&ドロップエリア
   - または「ファイル選択」ボタン
   - mp4をドロップ → 即座に処理開始

2. **進捗画面**
   - 現在のステップ表示
     - 「音声抽出中...」
     - 「文字起こし中... (推定 X分)」
     - 「AI分析中...」
     - 「動画カット中...」
   - シンプルなスピナー + ステップ名

3. **完了画面**
   - 「完了しました」メッセージ
   - 統計情報:
     - 元の長さ / カット後の長さ
     - カット箇所数
     - 削減率(%)
   - 「出力フォルダを開く」ボタン
     - macOSの`open`コマンドで`workspace/output/`を開く
   - 「もう一本処理する」ボタン → アップロード画面へ戻る

**UIに含めないもの:**
- 削除候補リスト
- 承認/却下操作
- プレビュー再生
- 確度表示

## 出力物

`workspace/output/{元ファイル名}/` に以下を保存:

```
workspace/output/20260423_business_talk/
├── cut.mp4              # カット済み動画(Vrewに投入)
├── cut.srt              # カット済みSRT(Vrewに投入)
└── original.srt         # 元の文字起こしSRT(比較・デバッグ用)
```

## 本質的な仕組み: 文字と動画の同期カット

このツールの核心は **「文字を削ると、その時刻の動画も削られる」** という
Vrewと同じ挙動を自動化すること。

- Whisperの出力は各セリフに時刻情報が付く
- Claudeが「このセリフ削除」と判定
- その時刻区間をffmpegが動画からカット
- SRTも同じ区間を削除 + 残りの時刻を詰める

**Vrewとの違いは、削除判定を人間がやるかAIがやるかだけ。**
文字起こし → 削除判定 → 動画カットの仕組み自体は同じ。

### 時刻同期の正確性(最重要)

カット後のcut.mp4とcut.srtの時刻が一切ズレてはならない。
ズレるとVrewで開いた時に字幕と映像が合わなくなる。

**必須テストケース:**
- カット区間が1箇所のみの場合
- カット区間が連続している場合(ブロック5,6,7が全て削除)
- カット区間が飛び飛びの場合(ブロック3,7,15が削除)
- 動画の冒頭をカットする場合
- 動画の末尾をカットする場合

各ケースで、カット後のmp4を再生しながらcut.srtを表示して、
字幕と映像のタイミングが合っていることを確認する。

## 非要件(やらないこと)

- 削除候補の承認プロセス(完全自動)
- クラウド保存、ユーザー認証
- 複数動画の同時処理
- 字幕の見た目カスタマイズ(Vrewでやる)
- 音声処理(ノイズ除去等)
- 複数言語対応(日本語専用)
- 削除候補のプレビュー・確度表示

## 動作確認テスト

- [ ] 5分の動画をアップロード → 完了まで一本道で通る
- [ ] Whisperの文字起こしに固有名詞「オルカン」「技人国」が正しく出る
- [ ] cut.mp4とcut.srtの時刻がズレていない(最重要)
- [ ] cut.mp4とcut.srtをVrewで開いて編集可能
- [ ] 処理時間: 15分動画で合計10分以内

## 運用の想定

1. 動画撮影(QuickTime + iPhone継続カメラ)
2. mp4をドラッグ&ドロップ
3. 放置(10分程度)
4. 完了通知 → 出力フォルダ開く
5. cut.mp4 と cut.srt をVrewに投入
6. Vrewで仕上げ(エフェクト、サムネ連携、最終調整)
7. エクスポート → YouTube/TikTok

**もしAIのカットが過剰だった場合:**
- `workspace/input/` に元動画が残っている
- Vrewで全体を確認しながら手動調整
- プロンプトの傾向が気になるなら `config.yaml` の `cut_prompt` を調整して再実行
