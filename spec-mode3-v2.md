# モード3a・3b 要件定義書 (字幕レイアウト調整 v2)

## 概要

字幕レイアウトの調整を**結合**と**改行・分割**の2モードに分ける。

これまでの「モード3: 字幕レイアウト調整」は廃止し、
新しい2モードを別々に実装する。

## モード構成

| モード | 役割 | 入力 | 出力 |
|---|---|---|---|
| **モード3a: 結合判定** | クリップを意味単位に統合 | SRT | [MERGE]マーカー入りSRT + 結合指示書 |
| **モード3b: 改行・分割判定** | 字幕を読みやすく整える | 結合実行後のSRT | 改行+[SPLIT]マーカー入りSRT + 分割指示書 |

## 運用フロー全体

```
1. Vrewで動画アップ → 無音削除 → SRT出力
   ↓
2. モード2: 整形+カット判定
   出力: formatted_with_cuts.srt + cut_instructions_en.txt
   ↓
3. Shad校正([CUT]マーカー確認)
   ↓
4. Vrewにformatted_with_cuts.srt読み込み + カット指示書投入
   → カット実行
   ↓
5. VrewからSRT再エクスポート → cut.srt
   ↓
6. ★モード3a: 結合判定
   入力: cut.srt
   出力: srt_with_merges.srt + merge_instructions_en.txt
   ↓
7. Shad校正([MERGE]マーカー確認・修正)
   ↓
8. Vrewに修正済みSRT読み込み + 結合指示書投入
   → エージェントが Step 1(結合実行) → Step 2(マーカー削除) を順次実行
   ↓
9. VrewからSRT再エクスポート → merged.srt
   ↓
10. ★モード3b: 改行・分割判定
    入力: merged.srt
    出力: srt_with_layout.srt + split_instructions_en.txt
    ↓
11. Shad校正(改行・[SPLIT]確認)
    ↓
12. Vrewに修正済みSRT読み込み + 分割指示書投入
    → エージェントが Step 1(分割実行) → Step 2(マーカー削除) を順次実行
    ↓
13. 仕上げ(画像、エフェクト、サムネ) → 公開
```

---

## モード3a: 結合判定

### 入力

- SRTファイル1つ
- 想定: モード2 + Vrewカット実行後のSRT(cut.srt)

### 出力

```
workspace/output/{filename}_merges/
├── srt_with_merges.srt          # [MERGE]マーカー入りSRT
├── merge_instructions_en.txt    # 結合用英語指示書(2段階)
└── original.srt                 # 元のSRT(参照用)
```

### 結合判定ルール

**判定の基本方針:**

固定ルールではなく、**Shadさんの編集実例から学習**する方式。
config.yaml の `merge_examples` セクションに実例を蓄積し、
プロンプトに埋め込んでAIに参照させる。

**初期の判定基準:**

1. 文として完結していないブロック(連体形・連用形で終わる)
2. 連続するブロックで意味的に1文を構成
3. 主語と述語が分離されている
4. 5ブロック以内の関連性

これらは**初期値**であり、実例が増えるにつれて精度が上がる。

### マーカー方式

**2クリップの結合:**
```
24
00:01:03,510 --> 00:01:04,370
自分が
[MERGE-START]

25
00:01:04,370 --> 00:01:07,860
動いて、バケツ自分で
[MERGE-END]
```

**3クリップ以上の結合:**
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

### 結合指示書(2段階構造)

```
=== Vrew Agent Merge Instructions ===

This task has TWO SEQUENTIAL steps. Please complete both.

================================================================
# STEP 1: Merge clips with markers
================================================================

Find groups of clips marked with merge markers:
- [MERGE-START] indicates the first clip of a merge group
- [MERGE-MID] indicates middle clip(s) of a merge group  
- [MERGE-END] indicates the last clip of a merge group

For each merge group, combine the clips into ONE clip:
- Use the start time of the [MERGE-START] clip
- Use the end time of the [MERGE-END] clip
- Combine all caption texts (preserving line breaks if any)

Process merges in REVERSE chronological order
(latest groups first) to prevent clip number shifts.

After Step 1: All merges should be executed.
The merged captions may still contain marker text - that's OK,
because Step 2 will clean them up.

================================================================
# STEP 2: Remove all merge markers from captions  
================================================================

After Step 1 is complete, find and remove the following text strings
from ALL captions in the project:

- [MERGE-START]
- [MERGE-MID]
- [MERGE-END]

Just remove these specific marker strings.
Do not change any other text content.
Do not split or merge any clips in this step.

After Step 2: No marker text should remain in any caption.

================================================================
# Verification
================================================================

After completing both steps:
1. Search all captions for any remaining marker text
2. If any [MERGE-START], [MERGE-MID], or [MERGE-END] are found,
   repeat Step 2 to clean them up
3. Continue until no marker text remains

Expected number of merge groups: {merge_count}

Do not consider the task complete until:
- All merge groups have been combined
- No marker text remains in any caption
```

---

## モード3b: 改行・分割判定

### 入力

- SRTファイル1つ
- 想定: モード3a + Vrew結合実行後のSRT(merged.srt)

### 出力

```
workspace/output/{filename}_layout/
├── srt_with_layout.srt          # 改行適用済+[SPLIT]マーカー入り
├── split_instructions_en.txt    # 分割用英語指示書(2段階)
└── original.srt                 # 元のSRT(参照用)
```

### 改行・分割判定ルール

**判定の基本方針:**

固定ルールではなく、**Shadさんの編集実例から学習**する方式。
config.yaml の `split_examples` セクションに実例を蓄積。

**改行(SRTに直接適用):**
- 1クリップ内で字幕を改行する
- 時刻・ブロック数は変わらない
- 用途: 長い字幕を読みやすくする

**クリップ分割([SPLIT]マーカー):**
- 1クリップを複数クリップに分ける
- Vrewエージェントが時刻を再配分(文字数比例)
- 用途: 強調・テンポ調整

**改行と分割の使い分け:**
- これは**Shadさんの判断領域**
- 5文字で分割することもあれば、25文字を改行で1クリップにすることもある
- AIは初期判定をするが、**最終判断はShad**
- 校正結果がプロンプトに学習データとして蓄積される

### マーカー方式

**改行(直接SRTに適用):**
```
4
00:00:06,010 --> 00:00:13,140
今日は給与だけでは
人生の選択肢が増えない理由と、
事業投資でストック所得を得ると
```

**クリップ分割(テキスト内に [SPLIT] 埋め込み):**
```
4
00:00:06,010 --> 00:00:13,140
今日は[SPLIT]給与だけでは
人生の選択肢が増えない理由と、[SPLIT]事業投資で
ストック所得を得ると
```

**改行と分割を併用:**
```
4
00:00:06,010 --> 00:00:13,140
今日は[SPLIT]給与だけでは
人生の選択肢が増えない理由と、[SPLIT]事業投資で
ストック所得を得ると
```

### 分割指示書(2段階構造)

```
=== Vrew Agent Split Instructions ===

This task has TWO SEQUENTIAL steps. Please complete both.

================================================================
# STEP 1: Split clips at [SPLIT] markers
================================================================

Find clips with [SPLIT] markers within their caption text.

For each such clip, split it into multiple clips at each
[SPLIT] position:
- The original clip's time range is divided proportionally
  based on character count
- Each new clip inherits its corresponding caption portion

Process splits in REVERSE chronological order
(latest clips first) to prevent clip number shifts.

After Step 1: All splits should be executed.
The resulting captions may still contain [SPLIT] text - that's OK,
because Step 2 will clean them up.

================================================================
# STEP 2: Remove all [SPLIT] markers from captions
================================================================

After Step 1 is complete, find and remove the text string [SPLIT]
from ALL captions in the project.

Just remove [SPLIT].
Do not change any other text content.
Do not split or merge any clips in this step.

================================================================
# Verification
================================================================

After completing both steps:
1. Search all captions for any remaining [SPLIT] text
2. If any are found, repeat Step 2 to clean them up
3. Continue until no [SPLIT] text remains

Expected number of clips with splits: {split_count}

Do not consider the task complete until:
- All splits have been executed
- No [SPLIT] text remains in any caption
```

---

## 学習型プロンプトの仕組み

### config.yaml の構造

```yaml
# モード3a 結合判定用プロンプト
merge_prompt: |
  以下のSRTブロックから、結合候補を判定してください。
  Shadさんの過去の編集実例を参考にしてください。
  
  ## 結合の基本方針
  - 文として完結していないブロックを統合
  - 意味的に1文を構成する連続ブロックを統合
  - 短すぎるブロックを意味単位にまとめる
  
  ## 結合の実例
  {merge_examples}
  
  ## 入力ブロック
  {blocks}
  
  ## 出力形式
  {
    "merges": [
      {
        "indices": [24, 25],  // 結合するブロック番号
        "reason": "主語と述語が分離"
      },
      {
        "indices": [50, 51, 52],  // 3つ以上の結合
        "reason": "1文を3ブロックに分けてしまっている"
      }
    ]
  }

# モード3b 改行・分割用プロンプト
split_prompt: |
  以下のSRTブロックから、改行と分割の候補を判定してください。
  Shadさんの過去の編集実例を参考にしてください。
  
  ## 改行と分割の使い分け
  - 改行: 1クリップ内で字幕を読みやすく(時刻・ブロック数変わらず)
  - 分割: 1クリップを複数クリップに(強調・テンポ用)
  
  最終判断はShadさんが行うので、AIは候補を提案するのみ。
  
  ## 編集の実例
  {split_examples}
  
  ## 入力ブロック
  {blocks}
  
  ## 出力形式
  {
    "layouts": [
      {
        "index": 4,
        "newlines_at": [3],  // 文字位置で改行(3文字目の後)
        "splits_at": []       // 分割位置(なし)
      },
      {
        "index": 10,
        "newlines_at": [],
        "splits_at": [3, 25]  // 3文字目と25文字目の後で分割
      }
    ]
  }

# 結合の実例(Shadさんが校正した結果を蓄積)
merge_examples:
  - description: "主語と述語が分離"
    before: |
      ブロック24: 自分が
      ブロック25: 動いて、バケツ自分で
      ブロック26: バケツを持って水辺まで行けば
    after: |
      ブロック24-26を結合: 自分がバケツを持って水辺まで行けば
    reason: "主語「自分が」と述語が3ブロックに分散しているので統合"
  
  # 今後実例を追加していく場所
  # - description: "..."
  #   before: |
  #     ...
  #   after: |
  #     ...
  #   reason: "..."

# 分割・改行の実例
split_examples:
  - description: "強調したい言葉を独立クリップに"
    before: |
      ブロック4: 今日は給与だけでは人生の選択肢が増えない理由と事業投資でストック所得を得ると
    after: |
      ブロック4: 今日は (独立クリップ、強調)
      ブロック5: 給与だけでは / 人生の選択肢が増えない理由と (改行)
      ブロック6: 事業投資でストック所得を得ると
    reason: "「今日は」を強調するため独立クリップに、長い説明部分は改行で読みやすく"
  
  # 今後実例を追加していく場所
```

### 実例追加のフロー

```
1. Shadさんが完成版SRTをアップロード
   ↓
2. モード3a/3bの出力と比較分析
   ↓
3. 「ここを結合してくれて助かった」「ここは違う」のパターンを抽出
   ↓
4. config.yaml の merge_examples / split_examples に追加
   ↓
5. 次回のモード3a/3b実行時、AIが新しい実例も参照
   ↓
6. 精度向上
```

これは**手動作業**(Shadさんが「この実例を追加して」と依頼)。
将来的には自動化も検討。

---

## 技術実装

### ファイル変更

```
~/Documents/Claude/video-cutter/
├── app/
│   ├── srt_merger.py        ← 新規: モード3a
│   ├── srt_splitter.py      ← 新規: モード3b
│   ├── srt_layout.py        ← 廃止(中身は使わない、ファイルは残す)
│   ├── srt_cutter.py        ← 廃止(中身は使わない、ファイルは残す)
│   ├── main.py              ← 修正(/merge-srt, /split-srt エンドポイント追加)
│   └── ...
├── static/
│   ├── index.html           ← 修正(モード3aと3bを別カードに)
│   ├── app.js               ← 修正(2モード分のロジック追加)
│   └── style.css
├── config.yaml              ← 修正(merge_prompt, split_prompt, examples追加)
└── ...
```

### モード一覧(UI)

```
┌──────────────────────────────────┐
│ 1. 動画自動カット(モード1)         │
├──────────────────────────────────┤
│ 2. 整形+カット判定(モード2)        │ ← デフォルト
├──────────────────────────────────┤
│ 3. 結合判定(モード3a)              │
├──────────────────────────────────┤
│ 4. 改行・分割判定(モード3b)        │
└──────────────────────────────────┘
```

### app/srt_merger.py 骨格

```python
import anthropic
import json

def detect_merges(srt_content: str, config: dict) -> dict:
    """
    SRTから結合候補を検出。
    
    Returns:
        {
            "srt_with_merges": "[MERGE]マーカー入りSRT",
            "merge_count": 結合グループ数
        }
    """
    client = anthropic.Anthropic()
    blocks = parse_srt(srt_content)
    
    message = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=16000,
        messages=[{
            "role": "user",
            "content": config["merge_prompt"].format(
                blocks=json.dumps(blocks, ensure_ascii=False),
                merge_examples=format_examples(config["merge_examples"])
            )
        }]
    )
    
    result = json.loads(message.content[0].text)
    
    # SRTを再構築(マーカー追加)
    srt_with_merges = add_merge_markers(blocks, result["merges"])
    
    return {
        "srt_with_merges": srt_with_merges,
        "merge_count": len(result["merges"])
    }


def add_merge_markers(blocks: list, merges: list) -> str:
    """元のSRTに [MERGE-START/MID/END] マーカーを追加"""
    # 各マージグループの最初のブロックに MERGE-START
    # 中間に MERGE-MID
    # 最後に MERGE-END
    ...


def generate_merge_instructions(merge_count: int) -> str:
    """結合用英語指示書(2段階)を生成"""
    return f"""=== Vrew Agent Merge Instructions ===

[Step 1とStep 2の指示書テンプレート]

Expected number of merge groups: {merge_count}
"""
```

### app/srt_splitter.py 骨格

```python
def detect_splits(srt_content: str, config: dict) -> dict:
    """
    SRTから改行・分割候補を検出。
    
    Returns:
        {
            "srt_with_layout": "改行適用済+[SPLIT]マーカー入りSRT",
            "split_count": 分割候補ブロック数
        }
    """
    ...


def apply_layout(blocks: list, layouts: list) -> str:
    """
    layouts に従って:
    - newlines_at の位置に改行を入れる
    - splits_at の位置に [SPLIT] を埋め込む
    """
    ...


def generate_split_instructions(split_count: int) -> str:
    """分割用英語指示書(2段階)を生成"""
    ...
```

### main.py のエンドポイント追加

```python
@app.post("/merge-srt")
async def merge_srt_endpoint(srt: UploadFile):
    """モード3a: 結合判定"""
    content = (await srt.read()).decode('utf-8')
    config = load_config()
    
    result = srt_merger.detect_merges(content, config)
    instructions = srt_merger.generate_merge_instructions(result["merge_count"])
    
    output_dir = f"workspace/output/{srt.filename}_merges"
    os.makedirs(output_dir, exist_ok=True)
    
    with open(f"{output_dir}/srt_with_merges.srt", "w", encoding="utf-8") as f:
        f.write(result["srt_with_merges"])
    with open(f"{output_dir}/merge_instructions_en.txt", "w", encoding="utf-8") as f:
        f.write(instructions)
    with open(f"{output_dir}/original.srt", "w", encoding="utf-8") as f:
        f.write(content)
    
    return {"status": "ok", "output_path": output_dir, "merge_count": result["merge_count"]}


@app.post("/split-srt")
async def split_srt_endpoint(srt: UploadFile):
    """モード3b: 改行・分割判定"""
    content = (await srt.read()).decode('utf-8')
    config = load_config()
    
    result = srt_splitter.detect_splits(content, config)
    instructions = srt_splitter.generate_split_instructions(result["split_count"])
    
    output_dir = f"workspace/output/{srt.filename}_layout"
    os.makedirs(output_dir, exist_ok=True)
    
    with open(f"{output_dir}/srt_with_layout.srt", "w", encoding="utf-8") as f:
        f.write(result["srt_with_layout"])
    with open(f"{output_dir}/split_instructions_en.txt", "w", encoding="utf-8") as f:
        f.write(instructions)
    with open(f"{output_dir}/original.srt", "w", encoding="utf-8") as f:
        f.write(content)
    
    return {"status": "ok", "output_path": output_dir, "split_count": result["split_count"]}
```

---

## 動作確認テスト

- [ ] モード3a: SRTをアップロードして処理が完走
- [ ] モード3a: srt_with_merges.srt + merge_instructions_en.txt が出力
- [ ] モード3a: 結合指示書に Step 1 と Step 2 が含まれる
- [ ] モード3b: SRTをアップロードして処理が完走
- [ ] モード3b: srt_with_layout.srt + split_instructions_en.txt が出力
- [ ] モード3b: 改行が適切に入っている
- [ ] モード3b: [SPLIT]マーカーがテキスト内に埋め込まれている
- [ ] モード3b: 分割指示書に Step 1 と Step 2 が含まれる
- [ ] config.yaml の merge_examples / split_examples が読み込まれる
- [ ] 既存のモード1、モード2が壊れていない
- [ ] UIに4モードが表示される(モード3aと3bが別カード)

## Claude Codeへの依頼プロンプト

```
既存のvideo-cutterに「モード3a: 結合判定」「モード3b: 改行・分割判定」を追加してください。

現在のモード3(字幕レイアウト調整)は廃止し、2つの新モードに分けます。

詳細は spec-mode3-v2.md を参照してください。

実装手順:
1. config.yaml に追加
   - merge_prompt(結合判定用プロンプト)
   - split_prompt(改行・分割判定用プロンプト)
   - merge_examples(結合の実例、初期は1件)
   - split_examples(改行・分割の実例、初期は1件)
2. app/srt_merger.py を新規作成
   - detect_merges(): AI判定
   - add_merge_markers(): SRTにマーカー追加
   - generate_merge_instructions(): 2段階指示書生成
3. app/srt_splitter.py を新規作成
   - detect_splits(): AI判定
   - apply_layout(): 改行+SPLIT埋め込み
   - generate_split_instructions(): 2段階指示書生成
4. app/main.py に /merge-srt と /split-srt エンドポイントを追加
5. static/index.html にモード3aとモード3bを別カードで追加
6. static/app.js に両モードの処理ロジック追加
7. README に両モードの使い方を追記

重要な制約:
- モード1、モード2は壊さない
- 旧モード3(srt_layout.py, srt_cutter.py)はファイル残すがUIから削除
- 結合・分割の指示書は両方とも「2段階構造」(Step 1: 実行 / Step 2: マーカー削除)
- AIは固定ルールではなく、config.yamlの実例から学習する設計
- マーカー方式は既存のCUT判定と統一(字幕に書き込む方式)

動作確認:
- モード3a, 3bが別カードでUI表示される
- 各モードがエンドポイントを正しく呼ぶ
- 出力ファイルが3つずつ正しく生成される
- 指示書に Step 1 と Step 2 が明確に分かれている
- 既存のモード1、モード2は無傷

完了後、起動方法を教えてください。
```

---

## 想定タイムライン

| 時間 | 工程 |
|---|---|
| 0〜45分 | Claude Code実装 |
| 45〜50分 | サーバー再起動 |
| 50〜70分 | テストSRTで動作確認 |
| 70分〜 | Vrewエージェント連携テスト |

## 学習データの蓄積方針(運用)

Shadさんが各モードを使用後、完成版SRTをアップロードして
私(対話AI)が:

1. AIの初期判定 vs 完成版を比較
2. 採用パターン・却下パターンを抽出
3. config.yaml の examples セクションに追加する形式に整形
4. Shadさんが config.yaml にコピペで追加

これを繰り返すことで、AIの判定がShadさんの好みに最適化されていく。
